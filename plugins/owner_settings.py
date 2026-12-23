"""
Owner settings (/settings).

    🔗 shortener settings    on/off, domain, api key, verification time, default tutorial video, several shorteners
                             (failover / rotate, own tutorial video for every shortener), clear (with confirmation)
    💎 plan settings         UPI id, free trial, premium plans (duration + price)

Only the bot owner and admins can open it and change anything (checked again on every button press).
The api key is never shown: only "set / not set". Keys are stored encrypted.
"""
import logging
import time
from typing import Dict

from pyrogram import filters
from pyrogram.errors import MessageNotModified
from pyrogram.types import InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup

from bot import Bot
from config import OWNER_ID
from helper_func import is_admin
from database.database import kingdb
from core import autopost, multishort as ms, protect
from core.crypto import enc
from core.premium import MAX_PLANS, clean_contact, clean_upi, contact_url, parse_plan, plan_label
from core.shortener import clean_domain, is_public_domain, valid_http_url
from core.ui import esc, fmt_secs, parse_duration, sc, tick, tpl

log = logging.getLogger(__name__)
PENDING_TTL = 300
MIN_VERIFY, MAX_VERIFY = 60, 30 * 86400
MIN_TRIAL, MAX_TRIAL = 3600, 30 * 86400
_pending: Dict[int, dict] = {}

PROMPTS = {
    "dom": "🌐 send your shortener <b>domain</b>, e.g. <code>example.com</code>",
    "api": "🔑 send your shortener <b>api key</b>. your message will be deleted right away.",
    "time": "⏱ send the <b>verification time</b>, e.g. <code>12h</code>, <code>1d</code> or <code>30m</code> (1 minute to 30 days). send <code>0</code> for no verify time: users verify on every link.",
    "tut": "🎥 send the <b>default tutorial video link</b> (http or https). it is used for every shortener that has no video of its own. send <code>0</code> to remove it.",
    "mstut": "🎥 send the <b>tutorial video link</b> for this shortener (http or https). users who verify with it see this video. send <code>0</code> to remove it (the default video is used then).",
    "msdom": "🌐 send the <b>domain</b> of the shortener you want to add, e.g. <code>example.com</code>",
    "msapi": "🔑 send the <b>api key</b> of that shortener. your message will be deleted right away.",
    "purl": "🛠 send your <b>Protect API URL</b>, e.g. <code>https://api.example.com</code>. send <code>0</code> to remove it.",
    "pkey": "🔑 send your <b>Protect API key</b> (made in the Protect admin dashboard, starts with <code>mk_</code>). your message will be deleted right away. send <code>0</code> to remove it.",
    "upi": "💳 send your <b>UPI id</b> for the \"pay via UPI QR\" button, e.g. <code>name@bank</code>. send <code>0</code> to remove it.",
    "trial": "🎁 send the <b>free trial length</b>, e.g. <code>1d</code> or <code>12h</code> (1 hour to 30 days). send <code>0</code> to turn the trial off.",
    "contact": "📞 send the <b>contact</b> for the plans message: a <code>@username</code>, a t.me link or a numeric user id. send <code>0</code> to use the bot owner.",
    "plan": "➕ send the new plan as <b>duration price</b>, e.g. <code>7d 49</code> or <code>30d 129</code>",
    "ap_session": "🔑 send the <b>user session string</b> (Pyrogram string session) of the account that watches the target channel. your message will be deleted right away. send <code>0</code> to remove it.",
    "ap_target": "🎯 send the <b>target channel</b> to watch: <code>-1001234567890</code>, <code>@username</code> or a t.me link. the user session must be a member of it.",
    "ap_publish": "📤 send the <b>publish channel</b> (approved posts go here): <code>-1001234567890</code> or <code>@username</code>. the bot must be an admin there. send <code>0</code> to remove it.",
    "ap_review": "👤 send the <b>user id(s)</b> who get the Approve / Deny card, separated by space or comma. send <code>0</code> for the bot owner.",
    "ap_wait": "⏳ send the <b>album wait time</b> in seconds (2-30). the bot waits this long for the rest of an album before making the links.",
    "ap_idle": "⌛ send the <b>quiet time</b> in seconds (3-60): after a clicked bot link the bot is done when it sends no new file for this long.",
    "ap_maxwait": "⏱ send the <b>maximum wait</b> per link in seconds (10-300): how long the user session waits for the files of one link.",
    "ap_btn_img": "🖼 send the <b>button text</b> of the images link, e.g. <code>🖼 Get Images</code>",
    "ap_btn_file": "📥 send the <b>button text</b> of the files link, e.g. <code>📥 Get Files</code>",
    "ap_footer": "📝 send the <b>footer text</b> added under every published post (html allowed, 300 characters). send <code>0</code> for none.",
}
SCREEN_OF = {"dom": "sh", "api": "sh", "purl": "sh", "pkey": "sh", "time": "sh", "tut": "sh", "msdom": "ms", "msapi": "ms", "mstut": "ms",
             "upi": "pl", "trial": "pl", "plan": "pl", "contact": "pl",
             **{k: "ap" for k in ("ap_session", "ap_target", "ap_publish", "ap_review", "ap_wait", "ap_idle", "ap_maxwait", "ap_btn_img", "ap_btn_file", "ap_footer")}}


# ------------------------------------------------------------------ helpers
async def _owner(uid: int) -> bool:
    """Owner or any admin (name kept so the call sites stay the same)."""
    return uid == OWNER_ID or await kingdb.admin_exist(uid)


def _mask_key(key) -> str:
    return "••••••••" if key else sc("not set")


def _fmt_time(secs) -> str:
    try:
        secs = int(secs)
    except (TypeError, ValueError):
        return sc("not set")
    if secs == 0:
        return sc("none (verify every time)")
    if secs % 86400 == 0:
        return f"{secs // 86400}d"
    if secs % 3600 == 0:
        return f"{secs // 3600}h"
    return f"{max(secs // 60, 1)}m"


def _b(label: str, *data: str) -> Btn:
    return Btn(label, callback_data="os|" + "|".join(data))


CLOSE = Btn(sc("✖ close"), callback_data="close")


async def _show(query, text: str, kb):
    try:
        await query.message.edit_text(text, reply_markup=kb, disable_web_page_preview=True)
    except MessageNotModified:
        pass
    except Exception:
        await query.message.reply_text(text, reply_markup=kb, disable_web_page_preview=True)


# ------------------------------------------------------------------ screens
async def render(screen: str):
    cfg = await kingdb.get_cfg()
    entries = ms.clean(cfg.get("shorteners"))
    mode = ms.norm_mode(cfg.get("shortener_mode"))

    if screen == "sh":
        on = bool(cfg.get("shortener_on"))
        first = entries[0] if entries else None
        pon = bool(cfg.get("protect_on"))
        purl, pkey = await protect.settings()
        text = tpl("<b>『 shortener settings 』</b>\n<blockquote>shortener mode: {sm}\nprotect mode: {pm}\ndomain: {d}\napi key: {k}\n"
                   "protect url: {pu}\nprotect api key: {pk}\n"
                   "verification time: {t}\ntutorial video: {tv}\nshorteners: {sn}</blockquote>",
                   sm=tick(on), pm=tick(pon), pu=esc(protect.host_only(purl)) or sc("not set"), pk=_mask_key(pkey), d=esc(first["domain"]) if first else sc("not set"),
                   k=_mask_key(first["api"] if first else ""),
                   t=_fmt_time(await kingdb.get_verify_time()),
                   tv=(sc("default set") if cfg.get("tut_video") else sc("default not set"))
                   + f" • {sum(1 for e in entries if e['tut'])}/{len(entries)} " + sc("shorteners have own video"),
                   sn=f"{len(entries)}/{ms.MAIN_MAX} • {ms.mode_label(mode)}")
        rows = [[_b(f"{sc('shortener')} {tick(on)}", "tog"), _b(f"{sc('🛡 protect')} {tick(pon)}", "ptog")],
                [_b(sc("🌐 set domain"), "ask", "dom"), _b(sc("🔑 set api key"), "ask", "api")],
                [_b(sc("🛠 protect url"), "ask", "purl"), _b(sc("🔑 protect api key"), "ask", "pkey")],
                [_b(sc("⏱ verification time"), "ask", "time"), _b(sc("🎥 tutorial video"), "ask", "tut")],
                [_b(sc("🧩 shorteners") + f" {len(entries)}/{ms.MAIN_MAX}", "ms")],
                [_b(sc("🗑 clear"), "clr")],
                [_b(sc("‹ back"), "home"), CLOSE]]
        return text, Markup(rows)

    if screen == "ms":
        how = (sc("tries 1 → 2 → 3. the next one is used only when one fails.") if mode == ms.FAILOVER
               else sc("every new verification link uses the next shortener. a failing one is skipped."))
        how += "\n" + sc("🎥 = tutorial video of that shortener. users see the video of the shortener they verify with.")
        text = tpl("<b>『 shorteners 』</b>\n<blockquote>mode: {m}\nslots: {n}/{x}\n{how}</blockquote>\n",
                   m=ms.mode_label(mode), n=len(entries), x=ms.MAIN_MAX, how=how) + ms.render_list(entries, esc, sc)
        rows = [[_b(f"{'✅' if e['on'] else '❌'} {i + 1}. {esc(e['domain'])[:18]}", "mst", str(i)),
                 _b("🎥✅" if e["tut"] else "🎥", "mstut", str(i)), _b("🗑", "msd", str(i))]
                for i, e in enumerate(entries)]
        rows.append([_b(sc("mode:") + " " + ms.mode_label(mode), "msm")])
        rows.append([_b(sc("➕ add shortener"), "ask", "msdom")])
        rows.append([_b(sc("‹ back"), "sh"), CLOSE])
        return text, Markup(rows)

    if screen == "cf":
        text = tpl("<b>『 clear shortener settings? 』</b>\n<blockquote>this removes every shortener (domain and api key), the protect url and "
                   "protect api key, and switches shortener mode and protect mode off. verification time, tutorial video and plans are kept.</blockquote>")
        return text, Markup([[_b(sc("✅ confirm clear"), "cfy"), _b(sc("✖ cancel"), "cfn")]])

    if screen == "pl":
        plans = cfg.get("plans") or []
        upi = cfg.get("upi_id") or ""
        trial = int(cfg.get("trial_secs") or 0)
        users = len(await kingdb.list_premium())
        lines = "\n".join(f"{i}. {plan_label(p)}" for i, p in enumerate(plans, 1)) or sc("no plans added")
        text = tpl("<b>『 plan settings 』</b>\n<blockquote>upi id: {u}\ncontact: {c}\nfree trial: {t}\nplans: {n}/{m}\npremium users: {pu}</blockquote>\n",
                   u=f"<code>{esc(upi)}</code>" if upi else sc("not set"),
                   c=esc(cfg.get("contact") or "") or sc("bot owner"),
                   t=esc(fmt_secs(trial)) if trial else sc("off"), n=len(plans), m=MAX_PLANS, pu=users) + lines
        rows = [[_b(f"🗑 {i + 1}. {plan_label(p)}", "pld", str(i))] for i, p in enumerate(plans)]
        rows.append([_b(sc("➕ add plan"), "ask", "plan")])
        rows.append([_b(sc("💳 upi id"), "ask", "upi"), _b(sc("🎁 free trial"), "ask", "trial")])
        rows.append([_b(sc("📞 contact"), "ask", "contact")])
        rows.append([_b(sc("‹ back"), "home"), CLOSE])
        return text, Markup(rows)

    if screen == "ap":
        c = await autopost.conf()
        shown = lambda v: f"<code>{esc(v)}</code>" if v else sc("not set")
        text = tpl("<b>『 auto post 』</b>\n<blockquote>auto post: {on}\nuser session: {se}\nstatus: {st}\n"
                   "target channel: {tg}\npublish channel: {pb}\nreviewers: {rv}\n"
                   "split images / files: {sp}\ninclude images: {im}\npremium links: {pr}\nkeep caption: {ca}\ndetect t.me links: {lk}\n"
                   "album wait: {w}s • quiet: {qi}s • max wait: {mw}s\nbuttons: {b1} | {b2}\nfooter: {ft}</blockquote>\n"
                   "{how}",
                   on=tick(c["ap_on"]), se=_mask_key(c["has_session"]), st=esc(autopost.status[0]), tg=shown(c["ap_target"]),
                   pb=shown(c["ap_publish"]), rv=esc(", ".join(map(str, c["ap_review"]))), sp=tick(c["ap_split"]),
                   im=tick(c["ap_images"]), pr=tick(c["ap_premium"]), ca=tick(c["ap_caption"]), lk=tick(c["ap_links"]), w=c["ap_wait"], qi=c["ap_idle"], mw=c["ap_maxwait"],
                   b1=esc(c["ap_btn_img"]), b2=esc(c["ap_btn_file"]), ft=esc(c["ap_footer"][:40]) or sc("none"),
                   how=sc("every new post of the target channel becomes 1 single / batch link and waits for approve or deny. "
                          "deny never deletes the files."))
        rows = [[_b(f"{sc('auto post')} {tick(c['ap_on'])}", "aptog", "ap_on")],
                [_b(sc("🔑 session"), "ask", "ap_session"), _b(sc("🎯 target"), "ask", "ap_target")],
                [_b(sc("📤 publish"), "ask", "ap_publish"), _b(sc("👤 reviewers"), "ask", "ap_review")],
                [_b(f"{sc('split')} {tick(c['ap_split'])}", "aptog", "ap_split"), _b(f"{sc('images')} {tick(c['ap_images'])}", "aptog", "ap_images")],
                [_b(f"{sc('premium')} {tick(c['ap_premium'])}", "aptog", "ap_premium"), _b(f"{sc('caption')} {tick(c['ap_caption'])}", "aptog", "ap_caption")],
                [_b(f"{sc('t.me links')} {tick(c['ap_links'])}", "aptog", "ap_links")],
                [_b(sc("⌛ quiet time"), "ask", "ap_idle"), _b(sc("⏱ max wait"), "ask", "ap_maxwait")],
                [_b(sc("🖼 image btn"), "ask", "ap_btn_img"), _b(sc("📥 file btn"), "ask", "ap_btn_file")],
                [_b(sc("⏳ album wait"), "ask", "ap_wait"), _b(sc("📝 footer"), "ask", "ap_footer")],
                [_b(sc("‹ back"), "home"), CLOSE]]
        return text, Markup(rows)

    text = tpl("<b>『 owner settings 』</b>\n<blockquote>shortener, verification, premium plans and auto post.</blockquote>")
    rows = [[_b(sc("🔗 shortener settings"), "sh"), _b(sc("💎 plan settings"), "pl")], [_b(sc("📥 auto post"), "ap")], [CLOSE]]
    return text, Markup(rows)


# ------------------------------------------------------------------ typed answers
async def validate_and_save(kind: str, text: str):
    """Saves one setting. Returns an error text, or None when it was saved."""
    text = (text or "").strip()
    cfg = await kingdb.get_cfg()
    entries = ms.clean(cfg.get("shorteners"))

    if kind == "dom":
        dom = clean_domain(text)
        if not dom or not await is_public_domain(dom):
            return "that isn't a valid public domain. send something like example.com"
        if any(e["domain"] == dom for e in entries[1:]):
            return "that shortener is already in the list"
        if entries:
            if entries[0]["domain"] != dom:               # a new domain needs its own key
                entries[0] = {"domain": dom, "api": entries[0]["api"], "on": entries[0]["on"]}
        else:
            entries = [{"domain": dom, "api": "", "on": True}]
        await kingdb.set_cfg(shorteners=entries)
    elif kind == "api":
        if not 8 <= len(text) <= 200 or any(c.isspace() for c in text):
            return "an api key is 8-200 characters without spaces"
        if not entries:
            return "set the domain first"
        entries[0]["api"] = enc(text)
        await kingdb.set_cfg(shorteners=entries)
    elif kind == "purl":
        if text.lower() in ("0", "off"):
            await kingdb.set_cfg(protect_url="")
        else:
            bad = protect.validate_protect_url(text)
            if bad:
                return bad
            await kingdb.set_cfg(protect_url=text)
    elif kind == "pkey":
        if text.lower() in ("0", "off"):
            await kingdb.set_cfg(protect_key="")
        else:
            bad = protect.validate_protect_key(text)
            if bad:
                return bad
            await kingdb.set_cfg(protect_key=enc(text))
    elif kind == "time":
        if text.strip().lower() in ("0", "off", "none"):
            await kingdb.set_cfg(verify_time=0)                 # no verify time: verify on every link
        else:
            secs = parse_duration(text)
            if not secs or not MIN_VERIFY <= secs <= MAX_VERIFY:
                return "send a time between 1 minute and 30 days (like 30m, 12h or 1d), or 0 for no verify time"
            await kingdb.set_cfg(verify_time=int(secs))
    elif kind == "contact":
        if text.strip().lower() in ("0", "off"):
            await kingdb.set_cfg(contact="")
        else:
            url, bad = clean_contact(text)
            if bad:
                return bad
            await kingdb.set_cfg(contact=url)
    elif kind == "tut":
        if text.lower() in ("0", "off"):
            await kingdb.set_cfg(tut_video="")
        elif not valid_http_url(text):
            return "that link isn't valid. it must start with http:// or https://"
        else:
            await kingdb.set_cfg(tut_video=text)
    elif kind == "upi":
        if text.lower() in ("0", "off"):
            await kingdb.set_cfg(upi_id="")
        else:
            upi, bad = clean_upi(text)
            if bad:
                return bad
            await kingdb.set_cfg(upi_id=upi)
    elif kind == "trial":
        if text.lower() in ("0", "off"):
            await kingdb.set_cfg(trial_secs=0)
        else:
            secs = parse_duration(text)
            if not secs or not MIN_TRIAL <= secs <= MAX_TRIAL:
                return "send a time between 1 hour and 30 days, like 12h or 1d"
            await kingdb.set_cfg(trial_secs=int(secs))
    elif kind == "plan":
        plan, bad = parse_plan(text)
        if bad:
            return bad
        plans = list(cfg.get("plans") or [])
        if len(plans) >= MAX_PLANS:
            return f"you can add {MAX_PLANS} plans at most"
        if any(p["secs"] == plan["secs"] for p in plans):
            return "a plan with that duration already exists"
        plans.append(plan)
        plans.sort(key=lambda p: p["secs"])
        await kingdb.set_cfg(plans=plans)
    elif kind.startswith("ap_"):
        return await autopost.save_setting(kind, text)
    else:
        return "unknown setting"
    if kind in ("purl", "pkey") and not await protect.configured():
        await kingdb.set_cfg(protect_on=False)              # protect mode needs both the url and the key
    return None


async def _has_pending(_, __, message):
    u = getattr(message, "from_user", None)
    p = _pending.get(u.id) if u else None
    if not p:
        return False
    if p["expires"] < time.time():
        _pending.pop(u.id, None)
        return False
    return True


@Bot.on_message(filters.private & filters.create(_has_pending) & filters.text & ~filters.regex(r"^/"), group=-1)
async def on_answer(client, message):
    uid = message.from_user.id
    p = _pending.get(uid)
    if not p:
        return
    if not await _owner(uid):                               # never act for anybody else
        _pending.pop(uid, None)
        return message.stop_propagation()
    try:
        if p["kind"] == "msdom":                            # add shortener, step 1: its domain
            dom = clean_domain((message.text or "").strip())
            entries = ms.clean((await kingdb.get_cfg()).get("shorteners"))
            if not await is_public_domain(dom):
                err = "that doesn't look like a valid public domain"
            elif ms.has_domain(entries, dom):
                err = "that shortener is already in the list"
            elif len(entries) >= ms.MAIN_MAX:
                err = f"you can add {ms.MAIN_MAX} shorteners at most"
            else:                                           # step 2: its api key
                _pending[uid] = {**p, "kind": "msapi", "tmp": dom, "expires": time.time() + PENDING_TTL}
                await message.reply_text(f"<b>{PROMPTS['msapi']}</b>\n<code>{esc(dom)}</code>\n\n{sc('/cancel to stop.')}", quote=True)
                return message.stop_propagation()
        elif p["kind"] == "mstut":                          # tutorial video of one shortener
            url = (message.text or "").strip()
            entries = ms.clean((await kingdb.get_cfg()).get("shorteners"))
            if url.lower() in ("0", "off"):
                url = ""
            if url and not valid_http_url(url):
                err = "that link isn't valid. it must start with http:// or https://"
            else:
                new = ms.set_tut(entries, p.get("tmp", ""), url)
                if new is None:
                    err = "that shortener no longer exists"
                else:
                    await kingdb.set_cfg(shorteners=new)
                    err = None
        elif p["kind"] == "msapi":                          # add shortener, step 2
            key = (message.text or "").strip()
            if not 8 <= len(key) <= 200 or any(c.isspace() for c in key):
                err = "an api key is 8-200 characters without spaces"
            else:
                new, err = ms.add_entry((await kingdb.get_cfg()).get("shorteners"), p.get("tmp", ""), key)
                if not err:
                    await kingdb.set_cfg(shorteners=new)
        else:
            err = await validate_and_save(p["kind"], message.text)
    except Exception as e:
        log.error("owner settings save failed: %s", e, exc_info=True)
        err = "couldn't save that, try again"
    if p["kind"] in ("api", "msapi", "pkey", "ap_session"):         # keys never stay in the chat
        try:
            await message.delete()
        except Exception:
            pass
    if err:
        await message.reply_text(tpl("<b>⚠️ {e}</b>\n/cancel to stop.", e=sc(err)), quote=True)
        return message.stop_propagation()
    _pending.pop(uid, None)
    if p["kind"] in autopost.RESTART_KINDS or p["kind"] == "ap_publish":
        await autopost.start(client)                        # new session / channel -> reconnect now
    text, kb = await render(p.get("screen", "sh"))
    try:
        await client.edit_message_text(p["chat_id"], p["msg_id"], text, reply_markup=kb)
    except MessageNotModified:
        pass
    except Exception:
        await client.send_message(p["chat_id"], text, reply_markup=kb)
    message.stop_propagation()


@Bot.on_message(filters.command("cancel") & filters.private & filters.create(_has_pending), group=-1)
async def cancel_answer(client, message):
    _pending.pop(message.from_user.id, None)
    await message.reply_text(sc("<b>✅ cancelled.</b>"), quote=True)
    message.stop_propagation()


# ------------------------------------------------------------------ command + buttons
@Bot.on_message(filters.command("settings") & filters.private & is_admin)
async def settings_cmd(client, message):
    text, kb = await render("home")
    await message.reply_text(text, reply_markup=kb, quote=True)


@Bot.on_callback_query(filters.regex(r"^os\|"), group=-1)
async def os_cb(client, query):
    uid = query.from_user.id
    parts = (query.data.split("|") + ["", ""])[:3]
    action, arg = parts[1], parts[2]
    screen, alert, handled = "home", None, False
    if not await _owner(uid):                               # permission is checked here, not trusted from the UI
        await query.answer(sc("admins only"), show_alert=True)
        return query.stop_propagation()
    try:
        cfg = await kingdb.get_cfg()
        entries = ms.clean(cfg.get("shorteners"))
        if action in ("home", "sh", "ms", "pl", "ap"):
            screen = action
        elif action == "aptog":                             # auto post on/off switches
            screen = "ap"
            alert = await autopost.toggle(arg)
            if not alert and arg == "ap_on":
                await autopost.start(client)
                if (await autopost.conf())["ap_on"] and autopost.status[0].startswith("error"):
                    alert = autopost.status[0]
        elif action in ("mst", "msd", "msm"):               # shorteners list: switch on/off, remove, failover <-> rotate
            screen = "ms"
            if action == "msm":
                await kingdb.set_cfg(shortener_mode=ms.next_mode(cfg.get("shortener_mode")))
            else:
                new = (ms.toggle_entry if action == "mst" else ms.remove_entry)(entries, int(arg)) if arg.isdigit() else None
                if new is None:
                    alert = "that shortener no longer exists"
                else:
                    await kingdb.set_cfg(shorteners=new)
        elif action == "mstut":                             # 🎥 button of one shortener
            screen = "ms"
            if arg.isdigit() and int(arg) < len(entries):
                e = entries[int(arg)]
                _pending[uid] = {"kind": "mstut", "tmp": e["domain"], "expires": time.time() + PENDING_TTL,
                                 "chat_id": query.message.chat.id, "msg_id": query.message.id, "screen": "ms"}
                await query.answer()
                cur = f"\n<code>{esc(e['tut'])}</code>" if e["tut"] else ""
                await _show(query, f"<b>{PROMPTS['mstut']}</b>\n<code>{esc(e['domain'])}</code>{cur}\n\n{sc('/cancel to stop.')}",
                            Markup([[_b(sc("✖ cancel"), "askno")]]))
                handled = True
            else:
                alert = "that shortener no longer exists"
        elif action == "tog":
            screen = "sh"
            if not cfg.get("shortener_on") and not ms.usable(entries):
                alert = "set the domain and api key first"
            else:                                           # shortener mode and protect mode exclude each other
                now = not cfg.get("shortener_on")
                await kingdb.set_cfg(shortener_on=now, **({"protect_on": False} if now else {}))
        elif action == "ptog":
            screen = "sh"
            if cfg.get("protect_on"):
                await kingdb.set_cfg(protect_on=False)
            elif not ms.usable(entries):
                alert = "set the shortener domain and api key first"
            elif not await protect.configured():
                alert = "set the protect url and protect api key first"
            else:
                await kingdb.set_cfg(protect_on=True, shortener_on=False)
        elif action == "pld":                               # remove one plan
            screen = "pl"
            plans = list(cfg.get("plans") or [])
            if arg.isdigit() and int(arg) < len(plans):
                plans.pop(int(arg))
                await kingdb.set_cfg(plans=plans)
            else:
                alert = "that plan no longer exists"
        elif action == "ask" and arg == "msdom" and len(entries) >= ms.MAIN_MAX:
            screen, alert = "ms", f"you can add {ms.MAIN_MAX} shorteners at most"
        elif action == "ask" and arg == "plan" and len(cfg.get("plans") or []) >= MAX_PLANS:
            screen, alert = "pl", f"you can add {MAX_PLANS} plans at most"
        elif action == "ask" and arg in PROMPTS:
            _pending[uid] = {"kind": arg, "expires": time.time() + PENDING_TTL, "chat_id": query.message.chat.id,
                             "msg_id": query.message.id, "screen": SCREEN_OF[arg]}
            await query.answer()
            await _show(query, f"<b>{PROMPTS[arg]}</b>\n\n{sc('/cancel to stop.')}", Markup([[_b(sc("✖ cancel"), "askno")]]))
            handled = True
        elif action == "askno":
            screen = (_pending.pop(uid, None) or {}).get("screen", "sh")
        elif action == "clr":
            screen = "cf"                                   # destructive: ask first
        elif action == "cfy":
            if not await kingdb.clear_shortener():
                alert = "couldn't clear, try again"
            screen = "sh"
        elif action == "cfn":
            screen = "sh"
    except Exception as e:
        log.error("owner settings failed: %s", e, exc_info=True)
        alert, handled = "something went wrong", False
    if not handled:
        if alert:
            await query.answer(sc(alert), show_alert=True)
        else:
            await query.answer()
        await _show(query, *await render(screen))
    query.stop_propagation()
