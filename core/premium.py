"""Premium plan + UPI helpers."""
import io
import re
from typing import List, Optional, Tuple
from urllib.parse import quote

from config import OWNER_ID
from core.ui import fmt_secs, parse_duration

MAX_PLANS = 6
_PLAN_RE = re.compile(r"^\s*(\d+\s*[a-zA-Z]+)\s*[-–:\s]\s*[₹$]?\s*(\d+(?:\.\d{1,2})?)\s*$")
_UPI_RE = re.compile(r"^[A-Za-z0-9._-]{2,64}@[A-Za-z][A-Za-z0-9]{1,30}$")


def parse_plan(text: str) -> Tuple[Optional[dict], Optional[str]]:
    """'7d 49' / '7d - 49' / '30 days ₹129' -> ({'secs','price'}, None) or (None, error)."""
    m = _PLAN_RE.match(text or "")
    if not m:
        return None, "send it like: 7d 49   (duration, then price in ₹)"
    secs = parse_duration(m.group(1))
    if not secs or secs > 5 * 365 * 86400:
        return None, "bad duration. use 12h, 7d, 2w, 1mo or 1y"
    price = float(m.group(2))
    if not 0 < price <= 100000:
        return None, "the price must be between 1 and 100000"
    return {"secs": secs, "price": int(price) if price == int(price) else round(price, 2)}, None


_CONTACT_USER = re.compile(r"^@?([A-Za-z][A-Za-z0-9_]{4,31})$")
_CONTACT_LINK = re.compile(r"^https?://(?:t|telegram)\.me/([A-Za-z0-9_+/-]{3,64})$", re.I)


def clean_contact(text: str) -> Tuple[Optional[str], Optional[str]]:
    """@username / t.me link / numeric user id -> a URL for the Contact button."""
    t = (text or "").strip()
    m = _CONTACT_LINK.match(t)
    if m:
        return f"https://t.me/{m.group(1)}", None
    m = _CONTACT_USER.match(t)
    if m:
        return f"https://t.me/{m.group(1)}", None
    if t.isdigit() and 5 <= len(t) <= 15:
        return f"tg://user?id={t}", None
    return None, "send a @username, a t.me link or a numeric user id"


def contact_url(cfg: dict) -> str:
    """The Contact button target: the owner's choice, else the bot owner."""
    return (cfg or {}).get("contact") or f"tg://user?id={OWNER_ID}"


def plan_label(p: dict) -> str:
    return f"{fmt_secs(p['secs'])} • ₹{p['price']}"


def clean_upi(text: str) -> Tuple[Optional[str], Optional[str]]:
    value = (text or "").strip()
    if not _UPI_RE.match(value):
        return None, "send a valid UPI id like name@bank"
    return value, None


def upi_uri(upi: str, amount, name: str = "Premium", tr: str = "") -> str:
    return (f"upi://pay?pa={quote(upi, safe='@.-_')}&pn={quote(name or 'Premium')}&am={float(amount):g}&cu=INR"
            f"&tr={quote(tr)}&tn=Premium")


def make_upi_qr(upi: str, amount, name: str = "Premium", tr: str = ""):
    """PNG QR of a UPI payment link as a BytesIO for send_photo, or None when the qrcode package is missing."""
    try:
        import qrcode
    except ImportError:
        return None
    buf = io.BytesIO()
    qrcode.make(upi_uri(upi, amount, name, tr)).save(buf, format="PNG")
    buf.seek(0)
    buf.name = "qr.png"
    return buf
