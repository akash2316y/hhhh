"""
Premium (skips verification).

users    /plan  /premium   plans → pay via UPI QR → send the screenshot → the owner approves → premium
         /myplan           status, plus the free trial button
         /trial            one free trial per user (length set by the owner in /settings → plan settings)
admins   /addpremium <user id> <duration>      e.g. /addpremium 123456 30d
         /rempremium <user id>
         /premiumusers
         Approve / Reject buttons on every payment proof (owner and admins)

Plans, UPI id and the trial length are set by the owner in /settings → plan settings.
"""
import logging
import time
from typing import Dict

from pyrogram import filters
from pyrogram.errors import MessageNotModified
from pyrogram.types import InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup

from bot import Bot
from config import OWNER_ID
from database.database import kingdb
from helper_func import banUser, is_admin
from core.premium import contact_url, make_upi_qr, plan_label
from core.ui import buy_premium_label, esc, fmt_secs, fmt_ts, left, parse_duration, sc, tpl

log = logging.getLogger(__name__)
PROOF_TTL = 600
_waiting: Dict[int, dict] = {}                 # user id -> {"idx", "expires"}: sending a payment screenshot
CLOSE = Btn(sc("✖ close"), callback_data="close")


# ------------------------------------------------------------------ helpers
async def _is_staff(uid: int) -> bool:
    return uid == OWNER_ID or await kingdb.admin_exist(uid)


async def _plans() -> list:
    return list((await kingdb.get_cfg()).get("plans") or [])


async def _dm(client, uid: int, text: str):
    try:
        await client.send_message(uid, text)
    except Exception:
        pass


def _plan_cards(plans: list) -> str:
    return "\n".join(f"{i}. {plan_label(p)}" for i, p in enumerate(plans, 1))


async def _plans_view(uid: int):
    """(text, keyboard) of the plan list."""
    cfg = await kingdb.get_cfg()
    plans = list(cfg.get("plans") or [])
    exp = await kingdb.get_premium_expiry(uid)
    head = tpl("<b>『 premium 』</b>\n<blockquote>no verification. just open the link and get your files.</blockquote>\n")
    if exp:
        head += tpl("<blockquote>your premium: {l} left\nvalid till: {t}</blockquote>\n", l=left(exp), t=fmt_ts(exp))
    upi = cfg.get("upi_id")
    rows = []
    if not plans:
        body = sc("premium isn't on sale right now. please contact the admin.")
    elif not upi:
        body = _plan_cards(plans) + "\n\n" + sc("online payment isn't set up yet. please contact the admin to buy.")
    else:
        body = _plan_cards(plans) + "\n\n" + sc("pick a plan to pay via UPI QR.")
        rows = [[Btn(f"💳 {plan_label(p)}", callback_data=f"pm|pick|{i}")] for i, p in enumerate(plans)]
    if await _is_staff(uid):                      # tell the owner / admins exactly what is still missing
        missing = [m for m, ok in (("add at least one plan", bool(plans)), ("set the UPI id", bool(upi))) if not ok]
        if missing:
            body += "\n\n" + tpl("<blockquote>⚙️ admin: " + " and ".join(missing) + " in /settings → plan settings.</blockquote>")
    trial = int(cfg.get("trial_secs") or 0)
    if trial and not exp and not await kingdb.trial_used(uid):
        rows.append([Btn(sc(f"🎁 free trial • {fmt_secs(trial)}"), callback_data="pm|trial")])
    rows.append([Btn(sc("📞 contact"), url=contact_url(cfg))])
    rows.append([CLOSE])
    return head + body, Markup(rows)


async def _edit_or_send(client, query, text: str, kb):
    try:
        if query.message.photo:
            await query.message.delete()
            await client.send_message(query.message.chat.id, text, reply_markup=kb)
        else:
            await query.message.edit_text(text, reply_markup=kb, disable_web_page_preview=True)
    except MessageNotModified:
        pass
    except Exception:
        await client.send_message(query.message.chat.id, text, reply_markup=kb)


async def do_trial(uid: int) -> str:
    secs = int((await kingdb.get_cfg()).get("trial_secs") or 0)
    if secs <= 0:
        return "free trial isn't available"
    if await kingdb.is_premium(uid):
        return "you already have premium"
    if not await kingdb.claim_trial(uid):
        return "you already used your free trial"
    exp = await kingdb.add_premium(uid, secs)
    return f"🎁 trial active until {fmt_ts(exp)}"


# ------------------------------------------------------------------ commands (users)
@Bot.on_message(filters.command(["plan", "premium"]) & filters.private & ~banUser)
async def plan_cmd(client, message):
    text, kb = await _plans_view(message.from_user.id)
    await message.reply_text(text, reply_markup=kb, quote=True)


@Bot.on_message(filters.command("myplan") & filters.private & ~banUser)
async def myplan_cmd(client, message):
    uid = message.from_user.id
    exp = await kingdb.get_premium_expiry(uid)
    if exp:
        body = tpl("<b>『 your plan 』</b>\n<blockquote>plan: premium 💎\nleft: {l}\nvalid till: {t}</blockquote>",
                   l=left(exp), t=fmt_ts(exp))
        kb = Markup([[Btn(sc("💎 extend"), callback_data="buy_prem")], [CLOSE]])
    else:
        body = tpl("<b>『 your plan 』</b>\n<blockquote>plan: free\nfiles need verification, premium skips it.</blockquote>")
        kb = Markup([[Btn(buy_premium_label(), callback_data="buy_prem")], [CLOSE]])
    await message.reply_text(body, reply_markup=kb, quote=True)


@Bot.on_message(filters.command("trial") & filters.private & ~banUser)
async def trial_cmd(client, message):
    await message.reply_text(sc(await do_trial(message.from_user.id)), quote=True)


# ------------------------------------------------------------------ buy flow (buttons)
@Bot.on_callback_query(filters.regex(r"^(buy_prem|pm\|.*)$"), group=-1)
async def buy_cb(client, query):
    uid = query.from_user.id
    if await kingdb.ban_user_exist(uid):
        await query.answer(sc("you are banned"), show_alert=True)
        return query.stop_propagation()
    parts = (query.data.split("|") + ["", ""])[:3]
    action, arg = ("plans", "") if query.data == "buy_prem" else (parts[1], parts[2])
    try:
        if action in ("ok", "no"):
            await _decide(client, query, action, arg)
        elif action == "plans":
            _waiting.pop(uid, None)
            await query.answer()
            text, kb = await _plans_view(uid)
            await _edit_or_send(client, query, text, kb)
        elif action == "trial":
            msg = await do_trial(uid)
            await query.answer(sc(msg), show_alert=True)
            text, kb = await _plans_view(uid)
            await _edit_or_send(client, query, text, kb)
        elif action == "pick":
            await _send_qr(client, query, arg)
        elif action == "paid":
            plans = await _plans()
            if not arg.isdigit() or int(arg) >= len(plans):
                await query.answer(sc("that plan no longer exists"), show_alert=True)
            else:
                _waiting[uid] = {"idx": int(arg), "plan": plans[int(arg)], "expires": time.time() + PROOF_TTL}
                await query.answer()
                await client.send_message(
                    uid, tpl("<b>📸 send the payment screenshot now.</b>\n<blockquote>one photo (or file). "
                              "/cancel to stop.</blockquote>"))
        else:
            await query.answer()
    except Exception as e:
        log.error("premium callback failed: %s", e, exc_info=True)
        try:
            await query.answer(sc("something went wrong"), show_alert=True)
        except Exception:
            pass
    query.stop_propagation()


async def _send_qr(client, query, arg: str):
    cfg = await kingdb.get_cfg()
    plans = list(cfg.get("plans") or [])
    upi = cfg.get("upi_id") or ""
    if not upi:
        return await query.answer(sc("the admin hasn't set a UPI id yet"), show_alert=True)
    if not arg.isdigit() or int(arg) >= len(plans):
        return await query.answer(sc("that plan no longer exists"), show_alert=True)
    idx, plan = int(arg), plans[int(arg)]
    ref = f"{query.from_user.id}{int(time.time()) % 100000}"
    buf = make_upi_qr(upi, plan["price"], "Premium", ref)
    cap = tpl("<b>💳 premium</b>\n<blockquote>amount: ₹{a}\nvalidity: {d}\nupi id: {u}\nref: <code>{r}</code></blockquote>\n",
              a=plan["price"], d=fmt_secs(plan["secs"]), u=f"<code>{esc(upi)}</code>", r=ref)
    cap += sc("scan with any UPI app, then tap the button below and send the screenshot.")
    kb = Markup([[Btn(sc("📸 i paid — send proof"), callback_data=f"pm|paid|{idx}")],
                 [Btn(sc("📞 contact"), url=contact_url(cfg))],
                 [Btn(sc("‹ back"), callback_data="pm|plans")]])
    await query.answer()
    try:
        await query.message.delete()
    except Exception:
        pass
    if buf:
        await client.send_photo(query.message.chat.id, buf, caption=cap, reply_markup=kb)
    else:                                                   # no qrcode package: the UPI id is enough to pay
        await client.send_message(query.message.chat.id, cap, reply_markup=kb)


# ------------------------------------------------------------------ payment proof → owner
async def _is_waiting(_, __, message):
    u = getattr(message, "from_user", None)
    p = _waiting.get(u.id) if u else None
    if not p:
        return False
    if p["expires"] < time.time():
        _waiting.pop(u.id, None)
        return False
    return True


@Bot.on_message(filters.command("cancel") & filters.private & filters.create(_is_waiting), group=-1)
async def cancel_proof(client, message):
    _waiting.pop(message.from_user.id, None)
    await message.reply_text(sc("✅ cancelled."), quote=True)
    message.stop_propagation()


@Bot.on_message(filters.private & filters.create(_is_waiting) & (filters.photo | filters.document), group=-1)
async def on_proof(client, message):
    uid = message.from_user.id
    p = _waiting.pop(uid, None)
    if not p:
        return
    plan = p["plan"]
    pid = f"{int(time.time())}{uid % 10000}"
    await kingdb.create_payment({"_id": pid, "user_id": uid, "amount": plan["price"], "secs": plan["secs"],
                                 "status": "pending"})
    u = message.from_user
    caption = tpl("<b>💳 payment proof</b>\n<blockquote>from: {n} <code>{id}</code>\nplan: {p}\namount: ₹{a}\nid: <code>{pid}</code></blockquote>",
                  n=esc(u.first_name or ""), id=uid, p=fmt_secs(plan["secs"]), a=plan["price"], pid=pid)
    kb = Markup([[Btn(sc("✅ approve"), callback_data=f"pm|ok|{pid}"), Btn(sc("❌ reject"), callback_data=f"pm|no|{pid}")]])
    staff = {OWNER_ID}
    try:
        staff.update(await kingdb.get_all_admins() or [])
    except Exception:
        pass
    sent = 0
    for target in staff:
        try:
            await client.copy_message(target, message.chat.id, message.id, caption=caption, reply_markup=kb)
            sent += 1
        except Exception as e:
            log.warning("proof delivery to %s failed: %s", target, e)
    if not sent:
        await kingdb.payment_data.delete_one({"_id": pid})
        await message.reply_text(sc("couldn't reach the admin. please contact them directly."), quote=True)
        return message.stop_propagation()
    await message.reply_text(tpl("<b>✅ proof sent.</b>\n<blockquote>you'll get a message as soon as the admin approves it.</blockquote>"),
                             quote=True)
    message.stop_propagation()


async def _decide(client, query, action: str, pid: str):
    """Approve / Reject button on a payment proof. Each payment can be decided only once."""
    if not await _is_staff(query.from_user.id):
        return await query.answer(sc("admins only"), show_alert=True)
    pay = await kingdb.move_payment(pid, ["pending"], "approved" if action == "ok" else "rejected")
    if pay is None:
        return await query.answer(sc("this payment was already handled"), show_alert=True)
    who = esc(query.from_user.first_name or "")
    if action == "ok":
        exp = await kingdb.add_premium(pay["user_id"], int(pay["secs"]))
        await _dm(client, pay["user_id"], tpl("<b>🎉 premium activated!</b>\n<blockquote>valid till: {t}\nno more verification.</blockquote>",
                                              t=fmt_ts(exp)))
        mark = f"✅ approved by {who}"
    else:
        await _dm(client, pay["user_id"], tpl("<b>❌ your payment wasn't approved.</b>\n<blockquote>if you paid, contact the admin with your payment id <code>{p}</code>.</blockquote>", p=pid))
        mark = f"❌ rejected by {who}"
    await query.answer(sc(mark.split(" by")[0]))
    try:
        base = query.message.caption.html if query.message.caption else ""
        await query.message.edit_caption(f"{base}\n\n<b>{mark}</b>")
    except Exception:
        pass


# ------------------------------------------------------------------ admin commands
def _usage(text: str) -> str:
    return tpl("<b>{t}</b>", t=text)


@Bot.on_message(filters.command("addpremium") & filters.private & is_admin)
async def add_premium_cmd(client, message):
    args = message.command[1:]
    secs = parse_duration(args[1]) if len(args) == 2 else None
    if len(args) != 2 or not args[0].lstrip("-").isdigit() or not secs:
        return await message.reply_text(_usage("use: /addpremium &lt;user id&gt; &lt;duration&gt;\nexample: /addpremium 123456789 30d"), quote=True)
    uid = int(args[0])
    exp = await kingdb.add_premium(uid, secs)
    await message.reply_text(tpl("<b>✅ premium added</b>\n<blockquote>user: <code>{u}</code>\nvalid till: {t}</blockquote>", u=uid, t=fmt_ts(exp)), quote=True)
    await _dm(client, uid, tpl("<b>🎉 premium activated!</b>\n<blockquote>valid till: {t}\nno more verification.</blockquote>", t=fmt_ts(exp)))


@Bot.on_message(filters.command("rempremium") & filters.private & is_admin)
async def rem_premium_cmd(client, message):
    args = message.command[1:]
    if len(args) != 1 or not args[0].lstrip("-").isdigit():
        return await message.reply_text(_usage("use: /rempremium &lt;user id&gt;"), quote=True)
    ok = await kingdb.remove_premium(int(args[0]))
    await message.reply_text(sc("✅ premium removed" if ok else "that user has no premium"), quote=True)


async def _names(client, ids: list) -> dict:
    """user id -> first name. Users Telegram can't resolve (deleted / never seen) are simply left out."""
    out = {}
    try:
        for u in await client.get_users(ids):
            out[u.id] = u.first_name
        return out
    except Exception:                                      # one bad id fails the whole batch: try one by one
        pass
    for uid in ids:
        try:
            out[uid] = (await client.get_users(uid)).first_name
        except Exception:
            continue
    return out


@Bot.on_message(filters.command("premiumusers") & filters.private & is_admin)
async def premium_users_cmd(client, message):
    users = await kingdb.list_premium()
    if not users:
        return await message.reply_text(sc("no premium users"), quote=True)
    shown = users[:60]
    names = await _names(client, [uid for uid, _ in shown])
    lines = [f'<a href="tg://user?id={uid}">{esc(names.get(uid) or "User")}</a> <code>{uid}</code> — {fmt_ts(exp)}'
             for uid, exp in shown]
    more = f"\n… +{len(users) - 60}" if len(users) > 60 else ""
    await message.reply_text(tpl("<b>💎 premium users ({n})</b>\n", n=len(users)) + "<blockquote expandable>" + "\n".join(lines) + more + "</blockquote>", quote=True)
