"""Small-caps typography + formatting helpers."""
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

IST = timezone(timedelta(hours=5, minutes=30))

_SC = dict(zip("abcdefghijklmnopqrstuvwxyz", "ᴀʙᴄᴅᴇғɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ"))
# html tags, {placeholders}, &entities; and /commands are never converted (a command must stay typeable)
_SKIP = re.compile(r"(<[^>]+>|\{[^}]*\}|&\w+;|(?<![\w/:.@#=&?%+~;-])/[A-Za-z][A-Za-z0-9_]{0,31}(?![\w/]))")


def sc(text: str) -> str:
    parts = _SKIP.split(text)
    for i in range(0, len(parts), 2):
        parts[i] = "".join(_SC.get(ch.lower(), ch) if ch.isascii() else ch for ch in parts[i])
    return "".join(parts)


def buy_premium_label() -> str:
    """Text of every Buy Premium button: 💸 on both sides."""
    return "💸 " + sc("buy premium") + " 💸"


def tpl(template: str, **kw) -> str:
    """Small-caps the template, then drop real values in (so names/domains are never restyled)."""
    out = sc(template)
    for k, v in kw.items():
        out = out.replace("{" + k + "}", str(v))
    return out


def esc(text) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def tick(on: bool) -> str:
    return "✅" if on else "❌"


def fmt_ts(ts: Optional[float]) -> str:
    if not ts:
        return sc("never")
    return datetime.fromtimestamp(ts, IST).strftime("%d %b %Y, %I:%M %p IST")


def left(ts: Optional[float], now: Optional[float] = None) -> str:
    if not ts:
        return sc("unlimited")
    secs = int(ts - (now or time.time()))
    if secs <= 0:
        return sc("expired")
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f"{d}{sc('d')} {h}{sc('h')}"
    if h:
        return f"{h}{sc('h')} {m}{sc('m')}"
    return f"{max(m, 1)}{sc('m')}"


def parse_duration(text: str) -> Optional[int]:
    """'30m' '12h' '7d' '2w' '1mo' '1y' (also long forms) -> seconds."""
    m = re.fullmatch(r"\s*(\d+)\s*([a-zA-Z]+)\s*", text or "")
    if not m:
        return None
    n, unit = int(m.group(1)), m.group(2).lower()
    table = (
        (("m", "min", "mins", "minute", "minutes"), 60),
        (("h", "hr", "hrs", "hour", "hours"), 3600),
        (("d", "day", "days"), 86400),
        (("w", "week", "weeks"), 7 * 86400),
        (("mo", "month", "months"), 30 * 86400),
        (("y", "yr", "year", "years"), 365 * 86400),
    )
    for names, size in table:
        if unit in names:
            return n * size if n > 0 else None
    return None


def fmt_secs(secs: int) -> str:
    """604800 -> '7 days', 7200 -> '2 hours'."""
    secs = int(secs)
    for name, size in (("year", 365 * 86400), ("month", 30 * 86400), ("day", 86400), ("hour", 3600), ("minute", 60)):
        if secs >= size and secs % size == 0:
            n = secs // size
            return f"{n} {name}{'s' if n != 1 else ''}"
    if secs >= 86400:
        return f"{secs / 86400:.1f} days"
    if secs >= 3600:
        return f"{secs / 3600:.1f} hours"
    return f"{max(secs // 60, 1)} minutes"


def get_exp_time(seconds: int) -> str:
    periods = [("ᴅᴀʏs", 86400), ("ʜᴏᴜʀs", 3600), ("ᴍɪɴs", 60), ("sᴇᴄs", 1)]
    result = ""
    for name, size in periods:
        if seconds >= size:
            value, seconds = divmod(seconds, size)
            result += f"{int(value)}{name} "
    return result.strip() if result else "0sᴇᴄs"
