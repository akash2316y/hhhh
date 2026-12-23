import os
import sys
import random
import asyncio
import subprocess
from bot import Bot
from database.database import kingdb
from pyrogram import Client, filters
from pyrogram.errors import FloodWait
from plugins.FORMATS import START_MSG, FORCE_MSG
from pyrogram.enums import ParseMode, ChatAction
from config import CUSTOM_CAPTION, OWNER_ID, PICS
from plugins.autoDelete import auto_del_notification, delete_message
from pyrogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton
from helper_func import banUser, is_userJoin, is_admin, subscribed, encode, decode, get_messages
from core.verify import needs_verification, create_link, alert_owner, can_open_premium_link
from core.premium import contact_url
from core.ui import buy_premium_label, get_exp_time, sc


@Bot.on_message(filters.command('start') & filters.private & ~banUser & subscribed)
async def start_command(client: Client, message: Message): 
    await message.reply_chat_action(ChatAction.CHOOSE_STICKER)
    id = message.from_user.id  
    
    if not await kingdb.present_user(id):
        try: await kingdb.add_user(id)
        except: pass
                
    text = message.text        
    if len(text)>7:
        await message.delete()

        try: base64_string = text.split(" ", 1)[1]
        except: return

        # the user came back from the shortener: ?start=verify_<token>
        if base64_string.startswith("verify_"):
            return await handle_verify(client, message, base64_string[7:])

        # premium link (/pgenlink): only premium users, admins and the owner. nobody is asked to verify.
        string = await decode(base64_string)
        if string and string.startswith("pget-"):
            if not await can_open_premium_link(id):
                return await send_premium_required(client, message)
            return await deliver_files(client, message, base64_string)

        # verification required (shortener on, not premium / admin / already verified)
        if await needs_verification(id):
            if await send_verify_screen(client, message, base64_string):
                return

        await deliver_files(client, message, base64_string)

    else:   
        reply_markup = InlineKeyboardMarkup(
    [
        [
            InlineKeyboardButton("🍁 Channel", url="https://t.me/Hindi_Sub_Donghua"),
            InlineKeyboardButton("♨️ Group", url="https://t.me/Donghuas_Discussion")
        ]
    ]
)

        await message.reply_photo(
            photo = random.choice(PICS),
            caption = START_MSG.format(
                first = message.from_user.first_name,
                last = message.from_user.last_name,
                username = None if not message.from_user.username else '@' + message.from_user.username,
                mention = message.from_user.mention,
                id = message.from_user.id
            ),
            reply_markup = reply_markup,
	        message_effect_id=5104841245755180586 #🔥
        )
        try: await message.delete()
        except: pass


async def send_verify_screen(client: Client, message: Message, base64_string: str) -> bool:
    """Shows the verification message. Returns False when every shortener failed (the caller then serves the
    files without verification and the owner is told)."""
    uid = message.from_user.id
    link, tut = await create_link(client.username, uid, base64_string)
    if not link:
        await alert_owner(client)
        return False

    cfg = await kingdb.get_cfg()
    # [ᴅᴏᴡɴʟᴏᴀᴅ] [ᴛᴜᴛᴏʀɪᴀʟ •]   (the tutorial button only when a tutorial link is set)
    row = [InlineKeyboardButton(sc("download"), url=link)]
    if tut:                                                # video of the shortener that made this link
        row.append(InlineKeyboardButton(sc("tutorial •"), url=tut))
    buttons = [row]
    if cfg.get("plans"):                                   # [ʙᴜʏ ᴘʀᴇᴍɪᴜᴍ]
        buttons.append([InlineKeyboardButton(buy_premium_label(), callback_data="buy_prem")])
    caption = "<b>" + sc("≡ your link is ready, kindly click on download button") + "</b>"
    markup = InlineKeyboardMarkup(buttons)
    try:
        await message.reply_photo(photo=random.choice(PICS), caption=caption, reply_markup=markup)
    except Exception:
        await message.reply(caption, reply_markup=markup)
    return True


async def send_premium_required(client: Client, message: Message):
    """A normal user opened a premium link (/pgenlink)."""
    cfg = await kingdb.get_cfg()
    caption = ("<b>" + sc("🔒 this is a premium link.") + "</b>\n"
               "<blockquote>" + sc("only premium users can open it. buy a plan to get access.") + "</blockquote>")
    markup = InlineKeyboardMarkup([
        [InlineKeyboardButton(buy_premium_label(), callback_data="buy_prem")],
        [InlineKeyboardButton(sc("📞 contact"), url=contact_url(cfg))],
    ])
    try:
        await message.reply_photo(photo=random.choice(PICS), caption=caption, reply_markup=markup)
    except Exception:
        await message.reply(caption, reply_markup=markup)


async def handle_verify(client: Client, message: Message, token: str):
    """The user opened the verification deep link. The token works once; then the file they asked for is sent."""
    uid = message.from_user.id
    pending = await kingdb.consume_verify_token(uid, token)
    if pending is None:
        return await message.reply("<b>⚠️ Yᴏᴜʀ ᴛᴏᴋᴇɴ ɪs ɪɴᴠᴀʟɪᴅ ᴏʀ ᴇxᴘɪʀᴇᴅ.</b>\n<blockquote>Pʟᴇᴀsᴇ ᴏᴘᴇɴ ʏᴏᴜʀ ғɪʟᴇ ʟɪɴᴋ ᴀɢᴀɪɴ ᴛᴏ ɢᴇᴛ ᴀ ɴᴇᴡ ᴏɴᴇ.</blockquote>")
    window = await kingdb.get_verify_time()
    valid = f"\n<blockquote>Vᴀʟɪᴅ ғᴏʀ {get_exp_time(window)}.</blockquote>" if window > 0 else ""
    await message.reply(f"<b>✅ Yᴏᴜʀ ᴛᴏᴋᴇɴ ʜᴀs ʙᴇᴇɴ ᴠᴇʀɪғɪᴇᴅ!</b>{valid}")
    if pending:
        await deliver_files(client, message, pending)


async def deliver_files(client: Client, message: Message, base64_string: str):
    id = message.from_user.id
    if True:
        string = await decode(base64_string)
        if not string:
            return
        argument = string.split("-")
        
        if len(argument) == 3:
            try:
                start = int(int(argument[1]) / abs(client.db_channel.id))
                end = int(int(argument[2]) / abs(client.db_channel.id))
            except:
                return
                    
            if start <= end:
                ids = range(start,end+1)
            else:
                ids = []
                i = start
                while True:
                    ids.append(i)
                    i -= 1
                    if i < end:
                        break
                            
        elif len(argument) == 2:
            try: ids = [int(int(argument[1]) / abs(client.db_channel.id))]
            except: return

        else:
            return
                    
        last_message = None
        await message.reply_chat_action(ChatAction.UPLOAD_DOCUMENT)  
        
        try: messages = await get_messages(client, ids)
        except: return await message.reply("<b><i>Sᴏᴍᴇᴛʜɪɴɢ ᴡᴇɴᴛ ᴡʀᴏɴɢ..!</i></b>")
            
        AUTO_DEL, DEL_TIMER, HIDE_CAPTION, CHNL_BTN, PROTECT_MODE = await asyncio.gather(kingdb.get_auto_delete(), kingdb.get_del_timer(), kingdb.get_hide_caption(), kingdb.get_channel_button(), kingdb.get_protect_content())   
        if CHNL_BTN: button_name, button_link = await kingdb.get_channel_button_link()
            
        for idx, msg in enumerate(messages):
            if bool(CUSTOM_CAPTION) & bool(msg.document):
                caption = CUSTOM_CAPTION.format(previouscaption = "" if not msg.caption else msg.caption.html, filename = msg.document.file_name)

            elif HIDE_CAPTION: #and (msg.document or msg.audio):
                caption = ""

            else:
                caption = "" if not msg.caption else msg.caption.html

            if CHNL_BTN:
                reply_markup = InlineKeyboardMarkup([[InlineKeyboardButton(text=button_name, url=button_link)]]) #if msg.document or msg.photo or msg.video or msg.audio else None
            else:
                reply_markup = msg.reply_markup   
                    
            try:
                copied_msg = await msg.copy(chat_id=id, caption=caption, parse_mode=ParseMode.HTML, reply_markup=reply_markup, protect_content=PROTECT_MODE)
                await asyncio.sleep(0.1)

                if AUTO_DEL:
                    asyncio.create_task(delete_message(copied_msg, DEL_TIMER))
                    if idx == len(messages) - 1: last_message = copied_msg

            except FloodWait as e:
                await asyncio.sleep(e.x)
                copied_msg = await msg.copy(chat_id=id, caption=caption, parse_mode=ParseMode.HTML, reply_markup=reply_markup, protect_content=PROTECT_MODE)
                await asyncio.sleep(0.1)
                
                if AUTO_DEL:
                    asyncio.create_task(delete_message(copied_msg, DEL_TIMER))
                    if idx == len(messages) - 1: last_message = copied_msg
                        
        if AUTO_DEL and last_message:
                asyncio.create_task(auto_del_notification(client.username, last_message, DEL_TIMER, base64_string))


##===================================================================================================================##

#TRIGGRED START MESSAGE FOR HANDLE FORCE SUB MESSAGE AND FORCE SUB CHANNEL IF A USER NOT JOINED A CHANNEL

##===================================================================================================================##   


@Bot.on_message(filters.command('start') & filters.private & ~banUser)
async def not_joined(client: Client, message: Message):
    temp = await message.reply(f"<i><b>Cʜᴇᴄᴋɪɴɢ...</b></i>")
    
    try:
        if not client.REQFSUB:
            buttons = client.FSUB_BUTTONS[:]

        else:
            user_id = message.from_user.id

            buttons = client.REQ_FSUB_BUTTONS['normal'][:]

            buttons.extend([chat_button for chat_id, chat_button in client.REQ_FSUB_BUTTONS['request'].items() if not await kingdb.reqSent_user_exist(chat_id, user_id)])

        try:
            buttons.append([InlineKeyboardButton(text='♻️ Tʀʏ Aɢᴀɪɴ', url=f"https://t.me/{client.username}?start={message.command[1]}")])
        except IndexError:
            pass

        buttons.sort(key=lambda b: b[0].text)

        await temp.edit(  
            text=FORCE_MSG.format(
                first=message.from_user.first_name,
                last=message.from_user.last_name,
                username=None if not message.from_user.username else '@' + message.from_user.username,
                mention=message.from_user.mention,
                id=message.from_user.id,
            ),
            reply_markup=InlineKeyboardMarkup(buttons)
        )
                
        try: await message.delete()
        except: pass
                        
    except Exception as e:
        print(f"Unable to perform forcesub buttons reason : {e}")
        return await temp.edit(f"<b><i>! Eʀʀᴏʀ, Cᴏɴᴛᴀᴄᴛ ᴅᴇᴠᴇʟᴏᴘᴇʀ ᴛᴏ sᴏʟᴠᴇ ᴛʜᴇ ɪssᴜᴇs @Heaven_Emperor</i>\n<blockquote expandable>Rᴇᴀsᴏɴ:</b> {e}</blockquote>")



#=====================================================================================##
#......... RESTART COMMAND FOR RESTARTING BOT .......#
#=====================================================================================##

@Bot.on_message(filters.command('restart') & filters.private & filters.user(OWNER_ID))
async def restart_bot(client: Client, message: Message):
    print("Restarting bot...")
    msg = await message.reply(text=f"<b><i><blockquote>⚠️ {client.name} ɢᴏɪɴɢ ᴛᴏ Rᴇsᴛᴀʀᴛ...</blockquote></i></b>")
    try:
        await asyncio.sleep(6)  # Wait for 6 seconds before restarting
        await msg.delete()
        args = [sys.executable, "main.py"]  # Adjust this if your start file is named differently
        os.execl(sys.executable, *args)
    except Exception as e:
        print(f"Error occured while Restarting the bot: {e}")
        return await msg.edit_text(f"<b><i>! Eʀʀᴏʀ, Cᴏɴᴛᴀᴄᴛ ᴅᴇᴠᴇʟᴏᴘᴇʀ ᴛᴏ sᴏʟᴠᴇ ᴛʜᴇ ɪssᴜᴇs @Heaven_Emperor</i></b>\n<blockquote expandable><b>Rᴇᴀsᴏɴ:</b> {e}</blockquote>")
    # Optionally, you can add cleanup tasks here
    #subprocess.Popen([sys.executable, "main.py"])  # Adjust this if your start file is named differently
    #sys.exit()
