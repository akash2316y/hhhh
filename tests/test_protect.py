import os
import asyncio, sys, types, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.update(TG_BOT_TOKEN="1:x", APP_ID="1", API_HASH="x", DATABASE_URL="x")
# --- stubs
calls = []
class Resp:
    def __init__(s, status, body): s.status, s._b = status, body
    async def text(s): return json.dumps(s._b)
    async def __aenter__(s): return s
    async def __aexit__(s, *a): pass
class Sess:
    queue = []
    def __init__(s, **k): pass
    async def __aenter__(s): return s
    async def __aexit__(s, *a): pass
    def post(s, url, json=None, headers=None):
        calls.append((url, json, headers)); return Resp(*Sess.queue.pop(0))
    def get(s, *a, **k): return Resp(200, {})
aio = types.ModuleType("aiohttp"); aio.ClientSession = Sess; aio.ClientTimeout = lambda **k: None; sys.modules["aiohttp"] = aio
for m in ("dotenv",):
    mod = types.ModuleType(m); mod.load_dotenv = lambda: None; sys.modules[m] = mod
crypt = types.ModuleType("cryptography"); fer = types.ModuleType("cryptography.fernet")
class Fernet:
    def __init__(s, k): pass
    def encrypt(s, b): return b[::-1]
    def decrypt(s, b): return b[::-1]
fer.Fernet = Fernet; fer.InvalidToken = Exception
sys.modules.update({"cryptography": crypt, "cryptography.fernet": fer})
db = types.ModuleType("database"); dbd = types.ModuleType("database.database")
CFG = {}
class K:
    async def get_cfg(s): return dict(CFG)
dbd.kingdb = K(); sys.modules.update({"database": db, "database.database": dbd})
from core import protect, multishort as ms
from core.crypto import enc

async def main():
    async def pub(d): return True
    protect.is_public_domain = pub
    # config + settings
    CFG.update(protect_url="https://guard.x.app", protect_key=enc("mk_secret123"),
               shorteners=[{"domain": "gplinks.in", "api": enc("SKEY12345"), "on": True, "tut": ""}], shortener_mode="failover")
    assert await protect.settings() == ("https://guard.x.app", "mk_secret123")
    assert await protect.configured()
    # success: header + payload
    Sess.queue = [(200, {"status": "success", "url": "https://guard.x.app/abc"})]
    link, used, why = await protect.link_through("https://t.me/bot?start=verify_1", True)
    assert link == "https://guard.x.app/abc" and used == "gplinks.in" and why == ""
    url, payload, hdr = calls[-1]
    assert url == "https://guard.x.app/protect" and hdr == {"X-API-Key": "mk_secret123"}
    assert payload == {"url": "https://t.me/bot?start=verify_1", "shortener_domain": "gplinks.in", "shortener_api": "SKEY12345"}, payload
    # expired key -> the API message is kept
    ms._down.clear()
    Sess.queue = [(401, {"status": "error", "message": "API key expired"})]
    link, used, why = await protect.link_through("https://t.me/bot?start=verify_2", True)
    assert link is None and why == "API key expired", why
    assert protect.last_error[0] == "API key expired"
    # missing key
    CFG["protect_key"] = ""
    ms._down.clear()
    link, used, why = await protect.link_through("https://x.com/a", True)
    assert link is None and "api key is not set" in why, why
    assert not await protect.configured()
    # validators / helpers
    assert protect.validate_protect_url("https://a.b") is None and protect.validate_protect_url("ftp://a")
    assert protect.validate_protect_key("short") and protect.validate_protect_key("mk_abcdefgh123") is None
    assert protect.endpoint("https://a.b") == "https://a.b/protect"
    assert protect.endpoint("https://a.b/api/protect/") == "https://a.b/api/protect"
    assert protect.host_only("https://a.b/secret/path") == "https://a.b/…"
    # domain check is cached (no DNS lookup on every verification link)
    seen = []
    async def counting(d): seen.append(d); return True
    protect.is_public_domain = counting; protect._dom_ok.clear()
    assert await protect._public_domain("x.example.com") and await protect._public_domain("x.example.com")
    assert seen == ["x.example.com"], seen
    print("all protect tests passed")
asyncio.run(main())
