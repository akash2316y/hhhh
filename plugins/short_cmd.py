"""/short <link>  (owner + admins): a protected link when Protect mode is ON, otherwise a normal short link."""
import re

from pyrogram import filters
from pyrogram.types import InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup

from bot import Bot
from core import multishort as ms, protect
from core.ui import esc, sc
from database.database import kingdb
from helper_func import is_admin

_URL = re.compile(r"https?://\S+")


@Bot.on_message(filters.command("short") & filters.private & is_admin)
async def short_cmd(client, message):
    parts = (message.text or "").split(maxsplit=1)
    source = parts[1] if len(parts) > 1 else ""
    if not source and message.reply_to_message:
        source = message.reply_to_message.text or message.reply_to_message.caption or ""
    found = _URL.search(source)
    if not found:
        return await message.reply_text("<b>" + sc("usage:") + "</b> /short https://example.com/page\n"
                                        + sc("or reply to a message that contains a link."), quote=True)
    cfg = await kingdb.get_cfg()
    if not ms.usable(cfg.get("shorteners")):
        return await message.reply_text(sc("<b>⚠️ set the shortener domain and api key first (/settings → shortener settings).</b>"), quote=True)
    use_protect = bool(cfg.get("protect_on"))
    wait = await message.reply_text(sc("<b>🛡 creating link...</b>" if use_protect else "<b>🔗 creating link...</b>"), quote=True)
    link, _, why = await protect.link_through(found.group(0), use_protect)
    if not link:
        return await wait.edit_text(f"<b>❌ {sc('failed')}</b>\n<blockquote>{esc(why or 'the shortener did not answer')}</blockquote>")
    title = "🛡 protected link" if use_protect else "🔗 short link"
    await wait.edit_text(f"<b>✅ {sc(title)}</b>\n<blockquote><code>{esc(link)}</code></blockquote>",
                         reply_markup=Markup([[Btn(sc("🔁 share"), url=f"https://t.me/share/url?url={link}"), Btn(sc("🔗 open"), url=link)]]),
                         disable_web_page_preview=True)
