"""Approve / Deny buttons of the auto post review card (core/autopost.py does the work)."""
from pyrogram import filters

from bot import Bot
from config import OWNER_ID
from core import autopost
from core.ui import sc
from database.database import kingdb


@Bot.on_callback_query(filters.regex(r"^ap\|[ad]\|[0-9a-f]{8}$"), group=-1)
async def autopost_cb(client, query):
    uid = query.from_user.id
    if not (uid == OWNER_ID or await kingdb.admin_exist(uid)):        # checked on every press
        await query.answer(sc("admins only"), show_alert=True)
        return query.stop_propagation()
    _, act, pid = query.data.split("|")
    if act == "a":
        await query.answer(sc("publishing..."))
        text, ok = await autopost.approve(client, pid, uid)
    else:
        text, ok = await autopost.deny(pid, uid)
    if ok:
        await autopost.finish_cards(client, pid)
        await query.answer(text)
    else:
        await query.answer(text, show_alert=True)
    query.stop_propagation()
