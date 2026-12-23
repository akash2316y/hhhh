"""Auto post: single / batch links by media type, Approve publishes, Deny keeps every file. Run: python tests/test_autopost.py"""
import asyncio, base64, os, sys, types
from types import SimpleNamespace as NS
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.update(TG_BOT_TOKEN="1:x", APP_ID="1", API_HASH="x", DATABASE_URL="x", OWNER_ID="111")

# ---- stubs (no telegram / mongo needed)
for m in ("dotenv",):
    mod = types.ModuleType(m); mod.load_dotenv = lambda: None; sys.modules[m] = mod
fer = types.ModuleType("cryptography.fernet")
class Fernet:
    def __init__(s, k): pass
    def encrypt(s, b): return b[::-1]
    def decrypt(s, b): return b[::-1]
fer.Fernet = Fernet; fer.InvalidToken = Exception
sys.modules.update({"cryptography": types.ModuleType("cryptography"), "cryptography.fernet": fer})
pg, pgt = types.ModuleType("pyrogram"), types.ModuleType("pyrogram.types")
class Btn:
    def __init__(s, text, url=None, callback_data=None): s.text, s.url, s.cb = text, url, callback_data
class Markup:
    def __init__(s, rows): s.rows = rows
pgt.InlineKeyboardButton, pgt.InlineKeyboardMarkup = Btn, Markup
sys.modules.update({"pyrogram": pg, "pyrogram.types": pgt})

class FakeDB:
    def __init__(s): s.cfg, s.posts, s.seen = {}, {}, set()
    async def get_cfg(s): return dict(s.cfg)
    async def set_cfg(s, **f): s.cfg.update(f)
    async def seen_post(s, k):
        if k in s.seen: return False
        s.seen.add(k); return True
    async def forget_post(s, k): s.seen.discard(k)
    async def create_post(s, d): d.setdefault("status", "pending"); s.posts[d["_id"]] = d
    async def get_post(s, pid): return s.posts.get(pid)
    async def set_post(s, pid, **f): s.posts[pid].update(f)
    async def move_post(s, pid, frm, to, **extra):
        p = s.posts.get(pid)
        if not p or p["status"] not in frm: return None
        before = dict(p); p.update(status=to, **extra); return before
fake = FakeDB()
dbd = types.ModuleType("database.database"); dbd.kingdb = fake
sys.modules.update({"database": types.ModuleType("database"), "database.database": dbd})
from core import autopost as ap
ap.COPY_GAP = 0

DB = -1001000000000
async def encode(s): return base64.urlsafe_b64encode(s.encode()).decode().strip("=")
async def decode(s): return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4)).decode()

class User:
    """user session: copy_message puts the post into the DB channel (ids 100, 101, ...)"""
    def __init__(s): s.next, s.copied, s.deleted = 100, [], []
    async def copy_message(s, to, frm, mid):
        s.copied.append((to, frm, mid)); s.next += 1; return NS(id=s.next - 1)
    async def delete_messages(s, *a, **k): s.deleted.append(a)
class Bot:
    def __init__(s): s.username, s.db_channel, s.sent, s.deleted, s.n = "mybot", NS(id=DB), [], [], 0
    async def get_messages(s, chat, mid): return NS(photo=NS(file_id=f"FILE{mid}"))
    async def send_photo(s, chat, fid, caption="", reply_markup=None):
        s.n += 1; s.sent.append(("photo", chat, fid, caption, reply_markup)); return NS(id=s.n)
    async def send_message(s, chat, text, reply_markup=None, **k):
        s.n += 1; s.sent.append(("text", chat, None, text, reply_markup)); return NS(id=s.n)
    async def edit_message_caption(s, *a, **k): pass
    async def edit_message_text(s, *a, **k): pass
    async def delete_messages(s, *a, **k): s.deleted.append(a)

def photo(i, cap=None, g=None): return NS(id=i, photo=NS(), caption=cap, text=None, media_group_id=g)
def video(i, cap=None, g=None): return NS(id=i, video=NS(), photo=None, caption=cap, text=None, media_group_id=g)
def doc(i): return NS(id=i, document=NS(), photo=None, video=None, caption=None, text=None)

async def main():
    # ---- media type
    assert ap.kind_of(photo(1)) == "image" and ap.kind_of(video(1)) == "file" and ap.kind_of(doc(1)) == "file"
    assert ap.kind_of(NS(id=1, text="hi", photo=None)) is None
    assert ap.runs([5, 6, 7, 9, 10, 20]) == [[5, 6, 7], [9, 10], [20]]
    assert ap.parse_chat("@abcde") == "abcde" and ap.parse_chat("-1001234567890") == -1001234567890
    assert ap.parse_chat("https://t.me/c/1234567890/5") == -1001234567890 and ap.parse_chat("hello") is None

    # ---- settings
    fake.cfg.update(ap_session=ap.enc("S" * 60), ap_target="src", ap_publish=-100777, ap_on=True)
    assert await ap.save_setting("ap_wait", "9") is None and fake.cfg["ap_wait"] == 9
    assert await ap.save_setting("ap_wait", "99") and await ap.save_setting("ap_review", "abc")
    assert await ap.save_setting("ap_review", "2220000, 3330000") is None and fake.cfg["ap_review"] == [2220000, 3330000]
    assert await ap.save_setting("ap_review", "0") is None
    assert await ap.toggle("ap_split") is None and fake.cfg["ap_split"] is False
    assert await ap.toggle("ap_split") is None and fake.cfg["ap_split"] is True

    # ---- single image + single video  -> two single links (split on)
    bot, user = Bot(), User()
    pid = await ap.process_post(bot, user, -100555, [photo(10, "Episode 5")], encode)
    post = fake.posts[pid]
    assert post["status"] == "pending" and len(post["groups"]) == 1 and post["groups"][0]["links"][0]["count"] == 1
    url = post["groups"][0]["links"][0]["url"]
    assert (await decode(url.split("start=")[1])) == f"get-{100 * abs(DB)}"          # same format as /genlink
    kind, chat, fid, text, kb = bot.sent[0]                                           # card -> owner, photo preview
    assert kind == "photo" and chat == 111 and "Episode 5" in text and url in text
    assert [b.text for b in kb.rows[0]] == ["✅ Approve", "❌ Deny"] and len(kb.rows) == 1 and len(kb.rows[0]) == 2

    # ---- album: 3 images + 2 files -> image batch + file batch, in order
    bot, user = Bot(), User()
    msgs = [photo(21, "Album", "g"), photo(22, None, "g"), photo(23, None, "g"), video(24, None, "g"), doc(25)]
    pid2 = await ap.process_post(bot, user, -100555, list(reversed(msgs)), encode)
    g = fake.posts[pid2]["groups"]
    assert [x["kind"] for x in g] == ["image", "file"] and [l["count"] for x in g for l in x["links"]] == [3, 2]
    first, last = (await decode(g[0]["links"][0]["url"].split("start=")[1])).split("-")[1:]
    assert (int(first) // abs(DB), int(last) // abs(DB)) == (g[0]["ids"][0], g[0]["ids"][-1]) and g[0]["ids"] == [100, 101, 102]
    assert [m[2] for m in user.copied] == [21, 22, 23, 24, 25]

    # ---- same post twice -> ignored
    assert await ap.process_post(bot, user, -100555, [photo(10, "Episode 5")], encode) is None
    # ---- text only -> nothing
    assert await ap.process_post(bot, user, -100555, [NS(id=50, text="hello", photo=None)], encode) is None

    # ---- split off -> one mixed batch ; images off -> files only ; premium -> pget
    fake.cfg.update(ap_split=False, ap_premium=True)
    pid3 = await ap.process_post(Bot(), User(), -100555, [photo(61), video(62)], encode)
    l = fake.posts[pid3]["groups"][0]["links"][0]
    assert fake.posts[pid3]["groups"][0]["kind"] == "mix" and l["count"] == 2
    assert (await decode(l["url"].split("start=")[1])).startswith("pget-")
    fake.cfg.update(ap_split=True, ap_premium=False, ap_images=False)
    pid4 = await ap.process_post(Bot(), User(), -100555, [photo(71), video(72)], encode)
    assert [x["kind"] for x in fake.posts[pid4]["groups"]] == ["file"]
    fake.cfg["ap_images"] = True

    # ---- APPROVE: published once, with the link button(s); a second tap is refused
    bot = Bot()
    msg, ok = await ap.approve(bot, pid2, 111)
    assert ok and fake.posts[pid2]["status"] == "approved"
    kind, chat, fid, text, kb = bot.sent[-1]
    assert chat == -100777 and "Album" in text and [r[0].text for r in kb.rows] == ["🖼 Get Images (3)", "📥 Get Files (2)"]
    assert kb.rows[0][0].url == g[0]["links"][0]["url"]
    n = len(bot.sent)
    assert (await ap.approve(bot, pid2, 111))[1] is False and (await ap.deny(pid2, 111))[1] is False and len(bot.sent) == n

    # ---- DENY: rejected, nothing published, NOTHING deleted (db channel + database untouched)
    bot, user = Bot(), User()
    before = dict(fake.posts[pid])
    msg, ok = await ap.deny(pid, 111)
    assert ok and fake.posts[pid]["status"] == "denied" and bot.sent == []
    assert bot.deleted == [] and user.deleted == [] and fake.posts[pid]["groups"] == before["groups"] and pid in fake.posts
    assert (await ap.approve(bot, pid, 111))[1] is False and bot.sent == []         # a denied post can't be published

    # ---- publish failure -> back to pending, can be retried
    fake.cfg["ap_publish"] = ""
    pid5 = await ap.process_post(Bot(), User(), -100555, [video(81)], encode)
    msg, ok = await ap.approve(Bot(), pid5, 111)
    assert not ok and "publish" in msg and fake.posts[pid5]["status"] == "pending"

    # ---- copy failure -> source post is forgotten (retry possible), error raised
    class Bad(User):
        async def copy_message(s, *a): raise RuntimeError("boom")
        async def download_media(s, m): raise RuntimeError("no download")
    try:
        await ap.process_post(Bot(), Bad(), -100555, [video(91)], encode); assert False
    except RuntimeError: pass
    assert "-100555:91" not in fake.seen
    # ================= t.me links (caption + buttons) =================
    fake.cfg.update(ap_publish=-100777, ap_idle=0.05, ap_maxwait=3, ap_images=True, ap_split=True, ap_links=True)
    ap.POLL = 0.01
    assert ap.parse_tme("https://t.me/FilesBot?start=abc_-1") == ("bot", "FilesBot", "abc_-1")
    assert ap.parse_tme("t.me/somechan/45") == ("post", "somechan", 45)
    assert ap.parse_tme("https://t.me/c/1234567890/7") == ("post", -1001234567890, 7)
    assert ap.parse_tme("https://t.me/+AbCdEf") is None and ap.parse_tme("https://t.me/somechan") is None
    assert ap.parse_tme("https://example.com/x") is None
    btn = NS(url="https://t.me/ButtonBot?start=zzz")
    m = NS(id=300, photo=NS(), caption="Get it: https://t.me/CapBot?start=one. and t.me/chan/9", text=None,
           entities=None, caption_entities=[NS(url="https://t.me/CapBot?start=one"), NS(url="https://t.me/EntBot?start=e1")],
           reply_markup=NS(inline_keyboard=[[btn, NS(url="https://example.com")], [NS(url=None)]]), media_group_id=None)
    assert ap.extract_links([m]) == ["https://t.me/CapBot?start=one", "t.me/chan/9",
                                     "https://t.me/EntBot?start=e1", "https://t.me/ButtonBot?start=zzz"]

    class LinkUser(User):
        """click a bot link -> the bot answers with files; read a channel post"""
        def __init__(s, replies):
            super().__init__(); s.replies, s.sent_to = replies, []
        async def get_chat(s, name): return NS(id=-9000 - len(name), title=name)
        async def send_message(s, chat, text):
            s.sent_to.append((chat, text))
            payload = text.split()[1]
            async def answer():
                for i, mm in enumerate(s.replies.get(payload, [])):
                    await asyncio.sleep(0.01)
                    mm.chat = NS(id=chat); await ap._on_private(mm)
            asyncio.create_task(answer())
        async def get_messages(s, chat, mid):
            return NS(id=mid, chat=NS(id=-100321), media_group_id=None, photo=None, video=NS(), empty=False)
        async def get_media_group(s, chat, mid): return []

    def botmsg(i): return NS(id=i, video=NS(), photo=None, caption=None, text=None, media_group_id=None)

    # bot link with 3 files -> batch ; bot link with 1 file -> single ; post link -> single ; own bot link -> skipped
    user = LinkUser({"one": [botmsg(1), botmsg(2), botmsg(3)], "e1": [botmsg(7)]})
    post_msg = NS(id=400, photo=NS(), video=None, caption="Ep 9 https://t.me/CapBot?start=one https://t.me/mybot?start=self https://t.me/chan/9",
                  text=None, entities=None, caption_entities=None,
                  reply_markup=NS(inline_keyboard=[[NS(url="https://t.me/EntBot?start=e1")]]), media_group_id=None)
    bot = Bot()
    pid = await ap.process_post(bot, user, -100555, [post_msg], encode)
    g = fake.posts[pid]["groups"]
    assert [x["kind"] for x in g] == ["image", "file", "file", "file"], [x["kind"] for x in g]
    assert [x["links"][0]["count"] for x in g] == [1, 3, 1, 1]                      # image single, bot batch, post single, bot single
    assert (await decode(g[1]["links"][0]["url"].split("start=")[1])).count("-") == 2   # batch link = get-<first>-<last>
    assert (await decode(g[2]["links"][0]["url"].split("start=")[1])).count("-") == 1   # single link
    assert g[1]["origin"] == "https://t.me/CapBot?start=one" and g[1]["ids"] == [101, 102, 103]
    assert [t for _, t in user.sent_to] == ["/start one", "/start e1"]                 # own bot link never clicked
    assert [m[2] for m in user.copied][1:4] == [1, 2, 3] and user.copied[1][1] == -9006   # copied from the bot chat
    assert not ap._collect                                                          # collectors cleaned up
    text = bot.sent[0][3]
    assert "CapBot?start=one" in text                                               # card shows where the files came from
    msg, ok = await ap.approve(bot, pid, 111)
    kb = bot.sent[-1][4]
    assert ok and [r[0].text for r in kb.rows] == ["🖼 Get Images", "📥 Get Files (3) #1", "📥 Get Files #2", "📥 Get Files #3"], [r[0].text for r in kb.rows]

    # link-only post (no own media): bot answers nothing -> no card, alert to reviewer, retry allowed
    bot, user = Bot(), LinkUser({})
    fake.cfg["ap_maxwait"] = 0.1
    only = NS(id=500, photo=None, video=None, caption=None, text="get https://t.me/DeadBot?start=x", entities=None,
              caption_entities=None, reply_markup=None, media_group_id=None)
    assert await ap.process_post(bot, user, -100555, [only], encode) is None
    assert len(bot.sent) == 1 and bot.sent[0][1] == 111 and "DeadBot" in bot.sent[0][3]      # reviewer is told which link had no files
    assert "-100555:500" not in fake.seen
    # links switched off -> not clicked
    fake.cfg["ap_links"] = False
    user = LinkUser({"x": [botmsg(1)]})
    assert await ap.process_post(Bot(), user, -100555, [NS(**{**only.__dict__, "id": 501})], encode) is None and user.sent_to == []
    # settings
    assert await ap.save_setting("ap_idle", "10") is None and await ap.save_setting("ap_idle", "1") and await ap.save_setting("ap_maxwait", "500")
    assert await ap.toggle("ap_links") is None and fake.cfg["ap_links"] is True
    print("ALL OK")

asyncio.run(main())
