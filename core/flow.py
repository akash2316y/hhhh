"""Marks an admin as being inside a /genlink /pgenlink /batch /pbatch conversation.

The messages the admin sends while the bot is asking for them (the forwarded post / post link) must be used
only by that conversation. Without this mark the plain `channel_post` handler can pick the same message up too:
it copies the post into the DB channel again and sends a second, NORMAL link next to the premium one.
"""
import time
from contextlib import asynccontextmanager
from typing import Dict

GRACE = 5                                                   # seconds after the conversation ends (late handler)
_active: Dict[int, int] = {}                                # user id -> running conversations
_until: Dict[int, float] = {}                               # user id -> busy until (grace period)


@asynccontextmanager
async def link_flow(uid: int):
    _active[uid] = _active.get(uid, 0) + 1
    try:
        yield
    finally:
        _active[uid] = _active.get(uid, 1) - 1
        if _active[uid] <= 0:
            _active.pop(uid, None)
        _until[uid] = time.time() + GRACE
        if len(_until) > 500:
            now = time.time()
            for k in [k for k, v in _until.items() if v < now]:
                _until.pop(k, None)


def in_link_flow(uid: int) -> bool:
    return uid in _active or _until.get(uid, 0) > time.time()
