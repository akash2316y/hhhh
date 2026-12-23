"""
Auto post: a user session watches one target Telegram channel. Every new post is turned into bot links and
sent to the reviewer(s) with exactly two buttons: ✅ Approve / ❌ Deny.

    detect      user session (not the bot) listens to the target channel; albums are collected into one post
    convert     media type decides the link:   1 item  -> single link  (get-<id>)
                                               2+ items -> batch link   (get-<first>-<last>)
                images and files can get their own link (split by type) - all of it is a setting
    review      the bot sends the card to the reviewers: caption + link(s) + [✅ Approve] [❌ Deny]
    approve     the post is published to the publish channel (caption + link button(s))
    deny        the post is only marked "denied". The files stay in the DB channel and in the database.
                Nothing in this module ever deletes a file or a message.

Every variable lives in /settings -> auto post (database first). The user session must be a member of the target
channel and an admin (post rights) of the DB channel; the bot must be an admin of the publish channel.
"""
import asyncio
import logging
import os
import re
import time
import uuid
from typing import List, Optional
from urllib.parse import parse_qs

from config import API_HASH, APP_ID, CHANNEL_ID, OWNER_ID
from core.crypto import dec, enc
from core.ui import esc, sc
from database.database import kingdb

log = logging.getLogger(__name__)

IMAGE, FILE, MIX = "image", "file", "mix"
ICON = {IMAGE: "🖼", FILE: "📁", MIX: "📦"}
TOGGLES = {"ap_on": "auto post", "ap_split": "split images / files", "ap_images": "include images",
           "ap_premium": "premium links", "ap_caption": "keep caption", "ap_links": "detect t.me links"}
RESTART_KINDS = ("ap_session", "ap_target", "ap_on")
DEFAULTS = dict(ap_on=False, ap_split=True, ap_images=True, ap_premium=False, ap_caption=True, ap_links=True, ap_wait=5,
                ap_idle=8, ap_maxwait=90,
                ap_btn_img="🖼 Get Images", ap_btn_file="📥 Get Files", ap_footer="")
MIN_WAIT, MAX_WAIT = 2, 30
POLL = 1.0                                                      # seconds between two checks while a bot sends its files
COPY_GAP = 0.5                                                  # seconds between two copies (flood safety)

status = ["off"]                                                # shown in /settings
_user = [None]                                                  # the user session client
_lock = [None]                                                  # one post is copied into the DB channel at a time
_albums: dict = {}
_tasks: set = set()
_collect: dict = {}                                              # bot chat id -> files the bot sent after we clicked its link
_bot_locks: dict = {}


# ------------------------------------------------------------------ settings
async def conf() -> dict:
    cfg = await kingdb.get_cfg()
    out = {k: cfg.get(k, v) for k, v in DEFAULTS.items()}
    out["ap_target"] = cfg.get("ap_target") or ""
    out["ap_publish"] = cfg.get("ap_publish") or ""
    out["ap_review"] = [int(x) for x in (cfg.get("ap_review") or [])] or [OWNER_ID]
    out["has_session"] = bool(cfg.get("ap_session"))
    out["_session"] = dec(cfg.get("ap_session") or "")
    return out


def parse_chat(text: str):
    """-100123.. id, @username or t.me link -> int / username, else None."""
    t = (text or "").strip()
    m = re.fullmatch(r"https?://t\.me/c/(\d+)(?:/\d+)*/?", t)
    if m:
        return int("-100" + m.group(1))
    m = re.fullmatch(r"(?:https?://t\.me/|@)([A-Za-z][A-Za-z0-9_]{3,31})/?", t)
    if m:
        return m.group(1)
    if re.fullmatch(r"-100\d{6,}", t):
        return int(t)
    return None


async def save_setting(kind: str, text: str) -> Optional[str]:
    """Saves one typed setting. Returns an error text, or None when it was saved."""
    text = (text or "").strip()
    off = text.lower() in ("0", "off", "none")
    if kind == "ap_session":
        if off:
            await kingdb.set_cfg(ap_session="", ap_on=False)
        elif not 50 <= len(text) <= 1500 or any(c.isspace() for c in text):
            return "that doesn't look like a session string (pyrogram string session, no spaces)"
        else:
            await kingdb.set_cfg(ap_session=enc(text))
    elif kind in ("ap_target", "ap_publish"):
        if off and kind == "ap_publish":
            await kingdb.set_cfg(ap_publish="", ap_on=False)
        else:
            chat = parse_chat(text)
            if chat is None:
                return "send a channel id like -1001234567890, a @username or a t.me link"
            await kingdb.set_cfg(**{kind: chat})
    elif kind == "ap_review":
        if off:
            await kingdb.set_cfg(ap_review=[])
        else:
            ids = re.split(r"[\s,]+", text)
            if not ids or not all(re.fullmatch(r"\d{5,15}", i) for i in ids) or len(ids) > 10:
                return "send up to 10 numeric user ids, separated by space or comma (0 = bot owner)"
            await kingdb.set_cfg(ap_review=[int(i) for i in ids])
    elif kind == "ap_wait":
        if not text.isdigit() or not MIN_WAIT <= int(text) <= MAX_WAIT:
            return f"send a number of seconds between {MIN_WAIT} and {MAX_WAIT}"
        await kingdb.set_cfg(ap_wait=int(text))
    elif kind in ("ap_idle", "ap_maxwait"):
        lo, hi = (3, 60) if kind == "ap_idle" else (10, 300)
        if not text.isdigit() or not lo <= int(text) <= hi:
            return f"send a number of seconds between {lo} and {hi}"
        await kingdb.set_cfg(**{kind: int(text)})
    elif kind in ("ap_btn_img", "ap_btn_file"):
        if not 1 <= len(text) <= 40:
            return "the button text must be 1-40 characters"
        await kingdb.set_cfg(**{kind: text})
    elif kind == "ap_footer":
        if len(text) > 300:
            return "the footer can be 300 characters at most"
        await kingdb.set_cfg(ap_footer="" if off else text)
    else:
        return "unknown setting"
    return None


async def toggle(name: str) -> Optional[str]:
    """Flips one on/off setting. Returns an error text, or None."""
    if name not in TOGGLES:
        return "unknown setting"
    c = await conf()
    if name == "ap_on" and not c["ap_on"]:
        if not c["has_session"]:
            return "set the user session string first"
        if not c["ap_target"]:
            return "set the target channel first"
        if not c["ap_publish"]:
            return "set the publish channel first"
    await kingdb.set_cfg(**{name: not c[name]})
    return None


# ------------------------------------------------------------------ media -> links (pure)
def kind_of(m) -> Optional[str]:
    """image for a photo, file for everything else that carries media, None for text / service messages."""
    if getattr(m, "photo", None):
        return IMAGE
    for attr in ("video", "document", "audio", "animation", "voice", "video_note"):
        if getattr(m, attr, None):
            return FILE
    return None


def plan_groups(msgs: list, c: dict) -> List[dict]:
    """[{kind, msgs}] - images and files are separate links when split is on."""
    items = [(kind_of(m), m) for m in sorted(msgs, key=lambda x: x.id)]
    items = [(k, m) for k, m in items if k and (k != IMAGE or c["ap_images"])]
    if not items:
        return []
    if not c["ap_split"]:
        return [{"kind": MIX, "msgs": [m for _, m in items]}]
    out = []
    for kind in (IMAGE, FILE):
        part = [m for k, m in items if k == kind]
        if part:
            out.append({"kind": kind, "msgs": part})
    return out


def runs(ids: List[int]) -> List[List[int]]:
    """Splits ids into runs of consecutive numbers (a batch link is a range, so it must be gapless)."""
    out: List[List[int]] = []
    for i in sorted(ids):
        if out and i == out[-1][-1] + 1:
            out[-1].append(i)
        else:
            out.append([i])
    return out


async def make_links(username: str, db_id: int, ids: List[int], premium: bool, encode) -> List[dict]:
    """One link per gapless run: 1 id -> single link, 2+ ids -> batch link (same format as /genlink and /batch)."""
    prefix, base, links = ("pget" if premium else "get"), abs(db_id), []
    for run in runs(ids):
        raw = f"{prefix}-{run[0] * base}" if len(run) == 1 else f"{prefix}-{run[0] * base}-{run[-1] * base}"
        links.append({"url": f"https://t.me/{username}?start={await encode(raw)}", "count": len(run)})
    return links


def post_caption(msgs: list) -> str:
    for m in sorted(msgs, key=lambda x: x.id):
        t = getattr(m, "caption", None) or getattr(m, "text", None)
        if t:
            return str(t).strip()
    return ""


def link_label(link: dict) -> str:
    return sc("single") if link["count"] == 1 else sc("batch") + f" · {link['count']}"


def card_text(post: dict, result: str = "") -> str:
    parts = [f"<b>{sc('📥 new post ready')}</b>"]
    cap = (post.get("caption") or "").strip()
    if cap:
        parts.append(f"<blockquote>{esc(cap[:400])}</blockquote>")
    for g in post["groups"]:
        for l in g["links"]:
            src = f"\n↳ {esc(g['origin'][:70])}" if g.get("origin") else ""
            parts.append(f"{ICON[g['kind']]} {link_label(l)}{src}\n{esc(l['url'])}")
    if post.get("notes"):
        parts.append("⚠️ " + "\n".join(esc(n[:90]) for n in post["notes"][:5]))
    if result:
        parts.append(f"<b>{result}</b>")
    return "\n\n".join(parts)


def post_markup(post: dict, c: dict):
    """The published post: one url button per link (numbered when there are several of the same kind)."""
    from pyrogram.types import InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup
    items = [(c["ap_btn_img"] if g["kind"] == IMAGE else c["ap_btn_file"], l)
             for g in post["groups"] for l in g["links"]]
    total = {}
    for name, _ in items:
        total[name] = total.get(name, 0) + 1
    done, rows = {}, []
    for name, l in items:
        done[name] = done.get(name, 0) + 1
        label = name + (f" ({l['count']})" if l["count"] > 1 else "") + (f" #{done[name]}" if total[name] > 1 else "")
        rows.append([Btn(label, url=l["url"])])
    return Markup(rows)


def review_markup(pid: str):
    """Exactly two buttons."""
    from pyrogram.types import InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup
    return Markup([[Btn("✅ Approve", callback_data=f"ap|a|{pid}"), Btn("❌ Deny", callback_data=f"ap|d|{pid}")]])


# ------------------------------------------------------------------ t.me links of the post (caption + buttons)
_TME = re.compile(r"(?:https?://)?(?:www\.)?(?:t|telegram)\.me/[^\s<>\"')\]]+", re.I)
_USER = re.compile(r"[A-Za-z][A-Za-z0-9_]{3,31}")


def parse_tme(url: str):
    """('bot', username, payload) for t.me/<bot>?start=<payload>, ('post', chat, message id) for t.me/<chan>/<id>
    and t.me/c/<id>/<id>, else None (invite links, stickers, plain channels ... are ignored)."""
    m = re.match(r"(?:https?://)?(?:www\.)?(?:t|telegram)\.me/(.+)", (url or "").strip(), re.I)
    if not m:
        return None
    path, _, query = m.group(1).partition("?")
    parts = path.strip("/").split("/")
    start = (parse_qs(query).get("start") or [""])[0]
    if len(parts) == 1 and _USER.fullmatch(parts[0]) and start:
        return ("bot", parts[0], start)
    if len(parts) == 3 and parts[0] == "c" and parts[1].isdigit() and parts[2].isdigit():
        return ("post", int("-100" + parts[1]), int(parts[2]))
    if len(parts) == 2 and _USER.fullmatch(parts[0]) and parts[1].isdigit():
        return ("post", parts[0], int(parts[1]))
    return None


def extract_links(msgs: list) -> List[str]:
    """Every t.me link found in the captions / texts, text-link entities and inline url buttons (no duplicates)."""
    out, seen = [], set()

    def add(u):
        u = (u or "").strip().rstrip(".,;:!?)")
        if u and u not in seen and parse_tme(u):
            seen.add(u)
            out.append(u)

    for m in sorted(msgs, key=lambda x: x.id):
        for u in _TME.findall(str(getattr(m, "caption", None) or getattr(m, "text", None) or "")):
            add(u)
        for ents in (getattr(m, "entities", None), getattr(m, "caption_entities", None)):
            for e in ents or []:
                add(getattr(e, "url", None))
        for row in getattr(getattr(m, "reply_markup", None), "inline_keyboard", None) or []:
            for b in row:
                add(getattr(b, "url", None))
    return out


async def fetch_link_files(user, link: str, c: dict, own_bot: str = ""):
    """'Clicks' one link with the user session. Returns (source chat id, media messages).
    bot link  -> sends /start <payload> to that bot and collects the files it sends (until it is quiet)
    post link -> reads that channel post (the whole album) and uses its media"""
    parsed = parse_tme(link)
    if not parsed:
        return None, []
    kind, target, extra = parsed
    if kind == "post":
        m = await user.get_messages(target, extra)
        if not m or getattr(m, "empty", False):
            return None, []
        msgs = await user.get_media_group(m.chat.id, m.id) if getattr(m, "media_group_id", None) else [m]
        return m.chat.id, [x for x in msgs if kind_of(x)]
    if own_bot and target.lower() == own_bot.lower():
        return None, []                                         # never click our own bot's links
    chat = await user.get_chat(target)
    lock = _bot_locks.setdefault(chat.id, asyncio.Lock())
    async with lock:                                            # one click at a time per bot
        st = {"msgs": [], "t": time.monotonic()}
        _collect[chat.id] = st
        try:
            await user.send_message(chat.id, f"/start {extra}")
            began = time.monotonic()
            while True:
                await asyncio.sleep(POLL)
                now = time.monotonic()
                if (st["msgs"] and now - st["t"] >= c["ap_idle"]) or now - began >= c["ap_maxwait"]:
                    break
        finally:
            _collect.pop(chat.id, None)
    return chat.id, list(st["msgs"])


# ------------------------------------------------------------------ copy into the DB channel
async def _flood_retry(fn, *a, **kw):
    try:
        return await fn(*a, **kw)
    except Exception as e:
        if type(e).__name__ != "FloodWait":
            raise
        await asyncio.sleep(int(getattr(e, "value", getattr(e, "x", 5)) or 5) + 1)
        return await fn(*a, **kw)


async def _reupload(user, db_id: int, m) -> int:
    """Fallback for channels that forbid copying: download with the user session and upload again."""
    path = await user.download_media(m)
    cap = getattr(m, "caption", None)
    cap = getattr(cap, "html", cap) or ""
    try:
        for attr, send in (("photo", user.send_photo), ("video", user.send_video), ("animation", user.send_animation),
                           ("audio", user.send_audio), ("voice", user.send_voice), ("video_note", user.send_video_note),
                           ("document", user.send_document)):
            if getattr(m, attr, None):
                extra = {} if attr in ("video_note",) else {"caption": cap}
                sent = await _flood_retry(send, db_id, path, **extra)
                return sent.id
        raise ValueError("unsupported media")
    finally:
        try:
            os.remove(path)                                     # only the temporary download is removed
        except Exception:
            pass


async def _copy_one(user, db_id: int, src_chat: int, m) -> int:
    try:
        sent = await _flood_retry(user.copy_message, db_id, src_chat, m.id)
        return sent.id
    except Exception as e:
        if type(e).__name__ == "FloodWait":
            raise
        log.warning("copy of %s:%s failed (%s), uploading again", src_chat, m.id, type(e).__name__)
        return await _reupload(user, db_id, m)


# ------------------------------------------------------------------ the flow
async def process_post(bot, user, src_chat: int, msgs: list, encode) -> Optional[str]:
    """Copies the post's media (and the files behind its t.me links) into the DB channel, builds the link(s) and
    sends the review card. Returns the post id."""
    if not msgs:
        return None
    c = await conf()
    msgs = sorted(msgs, key=lambda m: m.id)
    key = f"{src_chat}:{msgs[0].id}"
    links = extract_links(msgs) if c["ap_links"] else []
    groups = plan_groups(msgs, c)
    for g in groups:
        g["src"] = src_chat
    if not groups and not links:
        return None                                             # text only / images switched off: nothing to link
    if not await kingdb.seen_post(key):
        return None                                             # already handled
    notes = []
    for link in links:                                          # click every t.me link, outside the copy lock (can be slow)
        try:
            src, found = await fetch_link_files(user, link, c, getattr(bot, "username", ""))
        except Exception as e:
            log.warning("link %s failed: %s", link, e)
            notes.append(f"{link} → {type(e).__name__}")
            continue
        if found:
            groups.append({"kind": FILE, "msgs": sorted(found, key=lambda x: x.id), "src": src, "origin": link})
        elif parse_tme(link) and not (parse_tme(link)[0] == "bot" and parse_tme(link)[1].lower() == bot.username.lower()):
            notes.append(f"{link} → no files")
    if not groups:
        await kingdb.forget_post(key)                           # nothing to post: allow a retry
        if notes:
            await _alert(bot, f"⚠️ {sc('auto post: no files found')}\n" + "\n".join(esc(n) for n in notes[:5]))
        return None
    db_id = bot.db_channel.id
    try:
        if _lock[0] is None:
            _lock[0] = asyncio.Lock()                           # created inside the running loop (python 3.8 / 3.9 safe)
        async with _lock[0]:                                    # keeps the copied ids gapless
            for g in groups:
                g["ids"] = []
                for m in g["msgs"]:
                    g["ids"].append(await _copy_one(user, db_id, g["src"], m))
                    await asyncio.sleep(COPY_GAP)
    except Exception:
        await kingdb.forget_post(key)                           # copies already made stay in the DB channel
        raise
    out = []
    for g in groups:
        item = {"kind": g["kind"], "ids": g["ids"],
                "links": await make_links(bot.username, db_id, g["ids"], c["ap_premium"], encode)}
        if g.get("origin"):
            item["origin"] = g["origin"]
        out.append(item)
    first_image = next((g["ids"][0] for g in out if g["kind"] == IMAGE), None)
    pid = uuid.uuid4().hex[:8]
    post = {"_id": pid, "status": "pending", "src": key, "caption": post_caption(msgs), "groups": out,
            "thumb": first_image, "notes": notes, "cards": []}
    await kingdb.create_post(post)
    post["cards"] = await _send_cards(bot, post, c["ap_review"])
    await kingdb.set_post(pid, cards=post["cards"])
    return pid


async def _send_cards(bot, post: dict, reviewers: List[int]) -> list:
    cards, text, kb = [], card_text(post), review_markup(post["_id"])
    file_id = await _thumb_file_id(bot, post)
    for uid in reviewers:
        try:
            if file_id and len(text) <= 1000:
                msg = await bot.send_photo(uid, file_id, caption=text, reply_markup=kb)
                cards.append({"chat": uid, "id": msg.id, "photo": True})
            else:
                msg = await bot.send_message(uid, text, reply_markup=kb, disable_web_page_preview=True)
                cards.append({"chat": uid, "id": msg.id, "photo": False})
        except Exception as e:
            log.warning("could not send the review card to %s: %s", uid, e)
    return cards


async def _thumb_file_id(bot, post: dict) -> Optional[str]:
    if not post.get("thumb"):
        return None
    try:
        m = await bot.get_messages(bot.db_channel.id, post["thumb"])
        return m.photo.file_id if m and m.photo else None
    except Exception:
        return None


async def publish(bot, post: dict):
    c = await conf()
    if not c["ap_publish"]:
        raise ValueError("the publish channel is not set")
    parts = [esc(post["caption"][:700])] if (c["ap_caption"] and post.get("caption")) else []
    if c["ap_footer"]:
        parts.append(c["ap_footer"])
    text = "\n\n".join(parts) or "👇"
    kb = post_markup(post, c)
    file_id = await _thumb_file_id(bot, post)
    if file_id and len(text) <= 1000:
        await bot.send_photo(c["ap_publish"], file_id, caption=text, reply_markup=kb)
    else:
        await bot.send_message(c["ap_publish"], text, reply_markup=kb, disable_web_page_preview=True)


async def approve(bot, pid: str, uid: int) -> tuple:
    """(message, ok). Atomic: a second tap, or the other reviewer, gets "already handled"."""
    post = await kingdb.move_post(pid, ["pending"], "approved", by=uid)
    if post is None:
        return "already handled", False
    try:
        await publish(bot, post)
    except Exception as e:
        log.error("publish failed: %s", e, exc_info=True)
        await kingdb.move_post(pid, ["approved"], "pending")    # back to pending: Approve can be tried again
        return f"publish failed: {type(e).__name__}: {str(e)[:120]}", False
    await kingdb.set_post(pid, published=time.time())
    return "✅ published", True


async def deny(pid: str, uid: int) -> tuple:
    """Rejects the post. Files stay in the DB channel and in the database."""
    post = await kingdb.move_post(pid, ["pending"], "denied", by=uid)
    if post is None:
        return "already handled", False
    return "❌ denied (files kept)", True


async def finish_cards(bot, pid: str):
    """Removes the buttons from every reviewer's card and shows the result on it."""
    post = await kingdb.get_post(pid)
    if not post:
        return
    result = {"approved": "✅ " + sc("approved & published"), "denied": "❌ " + sc("denied · files kept")}.get(post["status"], "")
    text = card_text(post, result)
    for card in post.get("cards", []):
        try:
            if card.get("photo"):
                await bot.edit_message_caption(card["chat"], card["id"], text, reply_markup=None)
            else:
                await bot.edit_message_text(card["chat"], card["id"], text, reply_markup=None, disable_web_page_preview=True)
        except Exception:
            pass


# ------------------------------------------------------------------ the user session
def _spawn(coro):
    t = asyncio.create_task(coro)
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)


async def _alert(bot, text: str):
    for uid in (await conf())["ap_review"]:
        try:
            await bot.send_message(uid, text)
        except Exception:
            pass


async def _run(bot, user, chat_id: int, msgs: list):
    from helper_func import encode
    try:
        await process_post(bot, user, chat_id, msgs, encode)
    except Exception as e:
        log.error("auto post failed: %s", e, exc_info=True)
        await _alert(bot, f"⚠️ {sc('auto post failed')}: <code>{esc(type(e).__name__)}: {esc(str(e)[:150])}</code>")


async def _album(bot, user, m, gid):
    try:
        await asyncio.sleep((await conf())["ap_wait"])          # wait until the whole album has arrived
        try:
            msgs = await user.get_media_group(m.chat.id, m.id)
        except Exception:
            msgs = [m]
        await _run(bot, user, m.chat.id, msgs)
    finally:
        _albums.pop(gid, None)


async def _on_message(bot, user, m):
    if getattr(m, "media_group_id", None):
        gid = (m.chat.id, m.media_group_id)
        if gid not in _albums:
            _albums[gid] = True
            _spawn(_album(bot, user, m, gid))
    elif kind_of(m) or extract_links([m]):
        _spawn(_run(bot, user, m.chat.id, [m]))


async def _on_private(m):
    """Files a bot sends to the user session after a link was clicked."""
    st = _collect.get(m.chat.id)
    if st is not None and kind_of(m):
        st["msgs"].append(m)
        st["t"] = time.monotonic()


async def start(bot):
    """(Re)starts the user session from the saved settings. Safe to call at any time."""
    await stop()
    c = await conf()
    if not c["ap_on"]:
        status[0] = "off"
        return
    if not (c["_session"] and c["ap_target"] and c["ap_publish"]):
        status[0] = "session, target channel or publish channel not set"
        return
    from pyrogram import Client, filters
    from pyrogram.handlers import MessageHandler
    user = Client("autopost_user", api_id=APP_ID, api_hash=API_HASH, session_string=c["_session"], in_memory=True)
    try:
        await user.start()
        chat = await user.get_chat(c["ap_target"])
        user.add_handler(MessageHandler(lambda cl, m: _on_message(bot, cl, m), filters.chat(chat.id)))
        user.add_handler(MessageHandler(lambda cl, m: _on_private(m), filters.private & filters.incoming), group=1)
    except Exception as e:
        status[0] = f"error: {type(e).__name__}"
        log.error("auto post user session failed: %s", e, exc_info=True)
        try:
            await user.stop()
        except Exception:
            pass
        return
    _user[0] = user
    status[0] = f"watching {chat.title or chat.id}"
    log.info("auto post: %s", status[0])


async def stop():
    user, _user[0] = _user[0], None
    if user is not None:
        try:
            await user.stop()
        except Exception:
            pass
    status[0] = "off"
