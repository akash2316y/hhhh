
import time
from typing import Optional

import motor.motor_asyncio
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from config import DB_URI, DB_NAME, DEFAULT_VERIFY_TIME

class SidDataBase:

    def __init__(self, DB_URI, DB_NAME):
        self.dbclient = motor.motor_asyncio.AsyncIOMotorClient(DB_URI)
        self.database = self.dbclient[DB_NAME]

        self.user_data = self.database['users']
        self.channel_data = self.database['channels']
        self.admins_data = self.database['admins']
        self.banned_user_data = self.database['banned_user']
        self.autho_user_data = self.database['autho_user']
        self.auto_delete_data = self.database['auto_delete']
        self.hide_caption_data = self.database['hide_caption']
        self.protect_content_data = self.database['protect_content']
        self.channel_button_data = self.database['channel_button']
        self.del_timer_data = self.database['del_timer']
        self.channel_button_link_data = self.database['channelButton_link']
        self.rqst_fsub_data = self.database['request_forcesub']
        self.rqst_fsub_Channel_data = self.database['request_forcesub_channel']
        self.store_reqLink_data = self.database['store_reqLink']
        self.__abstract_forcesub_data = self.database['abstract_force_sub']
        self.cfg_data = self.database['main_cfg']              # shortener + plan settings (one document)
        self.verify_data = self.database['verify_status']
        self.premium_data = self.database['premium_users']
        self.trial_data = self.database['trial_used']
        self.payment_data = self.database['payments']
        self.post_data = self.database['autopost_posts']       # auto-detected channel posts waiting for approve / deny
        self.post_seen_data = self.database['autopost_seen']   # source posts already handled (never processed twice)
    
    
    #ABSTRACT FORCE SUB MANAGEMENT
    async def abstract_force_sub(
        self, 
        chat_id: int|None = None, folder_link: str|None = None, 
        *,
        update: bool = False, delete: bool = False
    ) -> bool | tuple[int|None, str|None] | None:
        if update and delete:
            raise ValueError("update and delete both can't be selected at a time!")
        
        collection = self.__abstract_forcesub_data
        id_filter = {"_id": "ABS-FSUB"}

        if not (chat_id or folder_link):
            if delete:
                return (await collection.delete_one(id_filter)).deleted_count > 0

            result = await collection.find_one(id_filter)
            return (result.get("chat_id"), result.get("folder_link")) if result else None

        if update:
            data = {k: v for k, v in [("chat_id", chat_id), ("folder_link", folder_link)] if v}
            
            result = await collection.update_one(
                id_filter,
                {"$set": data},
                upsert=True
            )
            return bool(result.upserted_id or result.modified_count)

    # CHANNEL BUTTON SETTINGS
    async def set_channel_button_link(self, button_name: str, button_link: str):
        await self.channel_button_link_data.delete_many({})  # Remove all existing documents
        await self.channel_button_link_data.insert_one({'button_name': button_name, 'button_link': button_link}) # Insert the new document
    
    async def get_channel_button_link(self):
        data = await self.channel_button_link_data.find_one({})
        if data:
            return data.get('button_name'), data.get('button_link')
        return 'Join Channel', 'https://t.me/btth480p'
    
    
    # DELETE TIMER SETTINGS
    async def set_del_timer(self, value: int):        
        existing = await self.del_timer_data.find_one({})
        if existing:
            await self.del_timer_data.update_one({}, {'$set': {'value': value}})
        else:
            await self.del_timer_data.insert_one({'value': value})
    
    async def get_del_timer(self):
        data = await self.del_timer_data.find_one({})
        if data:
            return data.get('value', 600)
        return 600
    
    # SET BOOLEAN VALUES FOR DIFFERENT SETTINGS

    async def set_auto_delete(self, value: bool):
        existing = await self.auto_delete_data.find_one({})
        if existing:
            await self.auto_delete_data.update_one({}, {'$set': {'value': value}})
        else:
            await self.auto_delete_data.insert_one({'value': value})
    
    async def set_hide_caption(self, value: bool):
        existing = await self.hide_caption_data.find_one({})
        if existing:
            await self.hide_caption_data.update_one({}, {'$set': {'value': value}})
        else:
            await self.hide_caption_data.insert_one({'value': value})
    
    async def set_protect_content(self, value: bool):
        existing = await self.protect_content_data.find_one({})
        if existing:
            await self.protect_content_data.update_one({}, {'$set': {'value': value}})
        else:
            await self.protect_content_data.insert_one({'value': value})
    
    async def set_channel_button(self, value: bool):
        existing = await self.channel_button_data.find_one({})
        if existing:
            await self.channel_button_data.update_one({}, {'$set': {'value': value}})
        else:
            await self.channel_button_data.insert_one({'value': value})
    
    async def set_request_forcesub(self, value: bool):
        existing = await self.rqst_fsub_data.find_one({})
        if existing:
            await self.rqst_fsub_data.update_one({}, {'$set': {'value': value}})
        else:
            await self.rqst_fsub_data.insert_one({'value': value})


    # GET BOOLEAN VALUES FOR DIFFERENT SETTINGS        
    
    async def get_auto_delete(self):
        data = await self.auto_delete_data.find_one({})
        if data:
            return data.get('value', False)
        return False
    
    async def get_hide_caption(self):
        data = await self.hide_caption_data.find_one({})
        if data:
            return data.get('value', False)
        return False
    
    async def get_protect_content(self):
        data = await self.protect_content_data.find_one({})
        if data:
            return data.get('value', False)
        return False
    
    async def get_channel_button(self):
        data = await self.channel_button_data.find_one({})
        if data:
            return data.get('value', False)
        return False
    
    async def get_request_forcesub(self):
        data = await self.rqst_fsub_data.find_one({})
        if data:
            return data.get('value', False)
        return False
    

    # USER MANAGEMNT
    async def present_user(self, user_id : int):
        found = await self.user_data.find_one({'_id': user_id})
        return bool(found)
    
    async def add_user(self, user_id: int):
        await self.user_data.insert_one({'_id': user_id})
        return
    
    async def full_userbase(self):
        user_docs = await self.user_data.find().to_list(length=None)
        user_ids = []
        for doc in user_docs:
            user_ids.append(doc['_id'])
            
        return user_ids
    
    async def del_user(self, user_id: int):
        await self.user_data.delete_one({'_id': user_id})
        return
    
    # CHANNEL MANAGEMENT
    async def channel_exist(self, channel_id: int):
        found = await self.channel_data.find_one({'_id': channel_id})
        return bool(found)
        
    async def add_channel(self, channel_id: int):
        if not await self.channel_exist(channel_id):
            await self.channel_data.insert_one({'_id': channel_id})
            return
    
    async def del_channel(self, channel_id: int):
        if await self.channel_exist(channel_id):
            await self.channel_data.delete_one({'_id': channel_id})
            return
    
    async def get_all_channels(self):
        channel_docs = await self.channel_data.find().to_list(length=None)
        channel_ids = [doc['_id'] for doc in channel_docs]
        return channel_ids
    
    # ADMIN USER MANAGEMENT
    async def admin_exist(self, admin_id: int):
        found = await self.admins_data.find_one({'_id': admin_id})
        return bool(found)
        
    async def add_admin(self, admin_id: int):
        if not await self.admin_exist(admin_id):
            await self.admins_data.insert_one({'_id': admin_id})
            return
    
    async def del_admin(self, admin_id: int):
        if await self.admin_exist(admin_id):
            await self.admins_data.delete_one({'_id': admin_id})
            return
    
    async def get_all_admins(self):
        users_docs = await self.admins_data.find().to_list(length=None)
        user_ids = [doc['_id'] for doc in users_docs]
        return user_ids
    
    
    # BAN USER MANAGEMENT
    async def ban_user_exist(self, user_id: int):
        found = await self.banned_user_data.find_one({'_id': user_id})
        return bool(found)
        
    async def add_ban_user(self, user_id: int):
        if not await self.ban_user_exist(user_id):
            await self.banned_user_data.insert_one({'_id': user_id})
            return
    
    async def del_ban_user(self, user_id: int):
        if await self.ban_user_exist(user_id):
            await self.banned_user_data.delete_one({'_id': user_id})
            return
    
    async def get_ban_users(self):
        users_docs = await self.banned_user_data.find().to_list(length=None)
        user_ids = [doc['_id'] for doc in users_docs]
        return user_ids
    
    
    # REQUEST FORCE-SUB MANAGEMENT
        
    # Initialize a channel with an empty user_ids array (acting as a set)
    async def add_reqChannel(self, channel_id: int):
        await self.rqst_fsub_Channel_data.update_one(
            {'_id': channel_id}, 
            {'$setOnInsert': {'user_ids': []}},  # Start with an empty array to represent the set
            upsert=True  # Insert the document if it doesn't exist
        )

    # Method 1: Add user to the channel set
    async def reqSent_user(self, channel_id: int, user_id: int):
        # Add the user to the set of users for a specific channel
        await self.rqst_fsub_Channel_data.update_one(
            {'_id': channel_id}, 
            {'$addToSet': {'user_ids': user_id}}, 
            upsert=True
        )

    # Method 2: Remove a user from the channel set
    async def del_reqSent_user(self, channel_id: int, user_id: int):
        # Remove the user from the set of users for the channel
        await self.rqst_fsub_Channel_data.update_one(
            {'_id': channel_id}, 
            {'$pull': {'user_ids': user_id}}
        )
        
    # Clear the user set (user_ids array) for a specific channel
    async def clear_reqSent_user(self, channel_id: int):
        if await self.reqChannel_exist(channel_id):
            await self.rqst_fsub_Channel_data.update_one(
                {'_id': channel_id}, 
                {'$set': {'user_ids': []}}  # Reset user_ids to an empty array
            )

    # Method 3: Check if a user exists in the channel set
    async def reqSent_user_exist(self, channel_id: int, user_id: int):
        # Check if the user exists in the set of the channel's users
        found = await self.rqst_fsub_Channel_data.find_one(
            {'_id': channel_id, 'user_ids': user_id}
        )
        return bool(found)

    # Method 4: Remove a channel and its set of users
    async def del_reqChannel(self, channel_id: int):
        # Delete the entire channel's user set
        await self.rqst_fsub_Channel_data.delete_one({'_id': channel_id})

    # Method 5: Check if a channel exists
    async def reqChannel_exist(self, channel_id: int):
        # Check if the channel exists
        found = await self.rqst_fsub_Channel_data.find_one({'_id': channel_id})
        return bool(found)

    # Method 6: Get all users from a channel's set
    async def get_reqSent_user(self, channel_id: int):
        # Retrieve the list of users for a specific channel
        data = await self.rqst_fsub_Channel_data.find_one({'_id': channel_id})
        if data:
            return data.get('user_ids', [])
        return []

    # Method 7: Get all available channel IDs
    async def get_reqChannel(self):
        # Retrieve all channel IDs
        channel_docs = await self.rqst_fsub_Channel_data.find().to_list(length=None)
        channel_ids = [doc['_id'] for doc in channel_docs]
        return channel_ids
        

    # Get all available channel IDs in store_reqLink_data
    async def get_reqLink_channels(self):
        # Retrieve all documents from store_reqLink_data
        channel_docs = await self.store_reqLink_data.find().to_list(length=None)
        # Extract the channel IDs from the documents
        channel_ids = [doc['_id'] for doc in channel_docs]
        return channel_ids

    # Get the stored link for a specific channel
    async def get_stored_reqLink(self, channel_id: int):
        # Retrieve the stored link for a specific channel_id from store_reqLink_data
        data = await self.store_reqLink_data.find_one({'_id': channel_id})
        if data:
            return data.get('link')
        return None

    # Set (or update) the stored link for a specific channel
    async def store_reqLink(self, channel_id: int, link: str):
        # Insert or update the link for the channel_id in store_reqLink_data
        await self.store_reqLink_data.update_one(
            {'_id': channel_id}, 
            {'$set': {'link': link}}, 
            upsert=True
        )

    # Delete the stored link and the channel from store_reqLink_data
    async def del_stored_reqLink(self, channel_id: int):
        # Delete the document with the channel_id in store_reqLink_data
        await self.store_reqLink_data.delete_one({'_id': channel_id})


    # ------------------------------------------------------------------ SHORTENER / PLAN SETTINGS
    async def get_cfg(self) -> dict:
        return await self.cfg_data.find_one({'_id': 'main'}) or {}

    async def set_cfg(self, **fields):
        await self.cfg_data.update_one({'_id': 'main'}, {'$set': fields}, upsert=True)

    async def get_verify_time(self) -> int:
        v = (await self.get_cfg()).get('verify_time')           # 0 = no verify time: verify on every link
        return DEFAULT_VERIFY_TIME if v is None else int(v)

    async def clear_shortener(self) -> bool:
        """Removes every shortener, the protect url / api key and switches shortener + protect mode off. Verification time, tutorial and plans are kept."""
        try:
            await self.cfg_data.update_one({'_id': 'main'},
                                           {'$set': {'shortener_on': False, 'protect_on': False},
                                            '$unset': {'shorteners': '', 'shortener_mode': '', 'protect_url': '', 'protect_key': ''}},
                                           upsert=True)
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------ VERIFY STATUS
    async def get_verify_status(self, user_id: int) -> dict:
        d = await self.verify_data.find_one({'_id': user_id}) or {}
        return {'is_verified': bool(d.get('is_verified', False)), 'verified_time': d.get('verified_time', 0),
                'verify_token': d.get('verify_token', ''), 'link': d.get('link', '')}

    async def update_verify_status(self, user_id: int, **fields):
        await self.verify_data.update_one({'_id': user_id}, {'$set': fields}, upsert=True)

    async def consume_verify_token(self, user_id: int, token: str) -> Optional[str]:
        """Single use: when the token is the user's current one -> verified, token cleared, returns the pending file
        link ('' if none). Wrong / used token -> None."""
        if not token:
            return None
        d = await self.verify_data.find_one_and_update(
            {'_id': user_id, 'verify_token': token},
            {'$set': {'is_verified': True, 'verified_time': time.time(), 'verify_token': ''}},
            return_document=ReturnDocument.BEFORE)
        return None if d is None else (d.get('link') or '')

    async def verify_stats(self) -> tuple:
        """(verified right now, ever verified)."""
        expire = await self.get_verify_time()
        now = time.time()
        total = await self.verify_data.count_documents({'is_verified': True})
        active = await self.verify_data.count_documents({'is_verified': True, 'verified_time': {'$gt': now - expire}})
        return active, total

    # ------------------------------------------------------------------ PREMIUM
    async def get_premium_expiry(self, user_id: int) -> Optional[float]:
        d = await self.premium_data.find_one({'_id': user_id})
        if d and d.get('expiry', 0) > time.time():
            return d['expiry']
        return None

    async def is_premium(self, user_id: int) -> bool:
        return await self.get_premium_expiry(user_id) is not None

    async def add_premium(self, user_id: int, secs: int) -> float:
        """Adds time on top of the running plan (or from now). Returns the new expiry."""
        base = await self.get_premium_expiry(user_id) or time.time()
        expiry = base + int(secs)
        await self.premium_data.update_one({'_id': user_id}, {'$set': {'expiry': expiry}}, upsert=True)
        return expiry

    async def remove_premium(self, user_id: int) -> bool:
        return (await self.premium_data.delete_one({'_id': user_id})).deleted_count > 0

    async def list_premium(self) -> list:
        docs = await self.premium_data.find({'expiry': {'$gt': time.time()}}).sort('expiry', 1).to_list(length=None)
        return [(d['_id'], d['expiry']) for d in docs]

    async def claim_trial(self, user_id: int) -> bool:
        """True only the first time for this user (atomic)."""
        try:
            await self.trial_data.insert_one({'_id': user_id, 'at': time.time()})
            return True
        except DuplicateKeyError:
            return False

    async def trial_used(self, user_id: int) -> bool:
        return bool(await self.trial_data.find_one({'_id': user_id}))

    # ------------------------------------------------------------------ PAYMENTS (UPI + screenshot)
    async def create_payment(self, doc: dict):
        doc['created'] = time.time()
        await self.payment_data.insert_one(doc)

    async def get_payment(self, pid: str) -> Optional[dict]:
        return await self.payment_data.find_one({'_id': pid})

    async def move_payment(self, pid: str, from_status: list, to_status: str) -> Optional[dict]:
        """Atomic status change. Returns the payment as it was, or None when it was not in one of from_status
        (so an approval can never be applied twice)."""
        return await self.payment_data.find_one_and_update(
            {'_id': pid, 'status': {'$in': from_status}},
            {'$set': {'status': to_status, 'updated': time.time()}},
            return_document=ReturnDocument.BEFORE)

    # ------------------------------------------------------------------ AUTO POSTS (approve / deny)
    async def seen_post(self, key: str) -> bool:
        """True only the first time a source post is seen (atomic)."""
        try:
            await self.post_seen_data.insert_one({'_id': key, 'at': time.time()})
            return True
        except DuplicateKeyError:
            return False

    async def forget_post(self, key: str):
        await self.post_seen_data.delete_one({'_id': key})

    async def create_post(self, doc: dict):
        doc['created'] = time.time()
        doc.setdefault('status', 'pending')
        await self.post_data.insert_one(doc)

    async def get_post(self, pid: str) -> Optional[dict]:
        return await self.post_data.find_one({'_id': pid})

    async def set_post(self, pid: str, **fields):
        await self.post_data.update_one({'_id': pid}, {'$set': fields})

    async def move_post(self, pid: str, from_status: list, to_status: str, **extra) -> Optional[dict]:
        """Atomic status change. Returns the post as it was, or None when it was not in one of from_status
        (so Approve / Deny can never be applied twice). It only changes the status: nothing is ever deleted."""
        return await self.post_data.find_one_and_update(
            {'_id': pid, 'status': {'$in': from_status}},
            {'$set': {'status': to_status, 'updated': time.time(), **extra}},
            return_document=ReturnDocument.BEFORE)


kingdb = SidDataBase(DB_URI, DB_NAME)
