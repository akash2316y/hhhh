"""Verification gate: who must verify, and the (shortened) verification link."""
import logging
import secrets
import string
import time
from typing import Optional, Tuple

from config import OWNER_ID
from database.database import kingdb
from core import multishort as ms
from core.ui import esc
from core import protect

log = logging.getLogger(__name__)
_last_alert = [0.0]


async def needs_verification(uid: int) -> bool:
    """True when this user has to verify before getting files.

    Not required for: the owner, admins, premium users, users verified within the verification time,
    or when the shortener is off / has no usable shortener."""
    cfg = await kingdb.get_cfg()
    if not (cfg.get("shortener_on") or cfg.get("protect_on")) or not ms.usable(cfg.get("shorteners")):
        return False
    if uid == OWNER_ID or await kingdb.admin_exist(uid) or await kingdb.is_premium(uid):
        return False
    st = await kingdb.get_verify_status(uid)
    window = await kingdb.get_verify_time()
    if window <= 0:                                         # verification time 0: verify on every link
        return True
    return not (st["is_verified"] and time.time() - float(st["verified_time"] or 0) < window)


async def can_open_premium_link(uid: int) -> bool:
    """Premium links (/pgenlink) open only for premium users, admins and the owner."""
    return uid == OWNER_ID or await kingdb.admin_exist(uid) or await kingdb.is_premium(uid)


async def create_link(bot_username: str, uid: int, pending_payload: str) -> Tuple[Optional[str], str]:
    """Issues a fresh single-use token (remembering the file the user asked for) and shortens the
    verification deep link with the configured shorteners (failover / rotate).

    Returns (verify link, tutorial video link). The video is the one of the shortener that made the link
    (else the default tutorial video). The link is None when every shortener failed."""
    alphabet = string.ascii_letters + string.digits
    token = "".join(secrets.choice(alphabet) for _ in range(12))
    await kingdb.update_verify_status(uid, is_verified=False, verify_token=token, link=pending_payload)
    direct = f"https://t.me/{bot_username}?start=verify_{token}"
    cfg = await kingdb.get_cfg()
    # Protect mode on: the verification link is masked through the Protect API, otherwise the plain shortener.
    link, used, why = await protect.link_through(direct, bool(cfg.get("protect_on")))
    if not link:
        log.error("verification link failed (%s), serving the file without verification", why)
        return None, ""
    return link, ms.tut_for(cfg.get("shorteners"), used, cfg.get("tut_video") or "")


async def alert_owner(client):
    """Every shortener failed: users get files without verification. Tell the owner at most once per 30 min."""
    if time.time() - _last_alert[0] < 1800:
        return
    _last_alert[0] = time.time()
    try:
        why = protect.last_error[0] if (await kingdb.get_cfg()).get("protect_on") and protect.last_error[0] else ""
        reason = f"\n<blockquote>protect api: {esc(why)}</blockquote>" if why else ""
        await client.send_message(
            OWNER_ID, "<b>⚠️ every shortener failed.</b>\n<blockquote>users are getting files without "
                      "verification until one works. check /settings → shortener settings.</blockquote>" + reason)
    except Exception:
        pass
