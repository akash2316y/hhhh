"""
Up to 5 URL shorteners with two modes:

  failover   the first shortener is used; when it fails the next one is tried, and so on.
  rotate     every new verification link starts with the next shortener (1, 2, 3, 1 ...); a failing one is skipped.

A shortener that fails goes on a short cooldown (tried last). When every shortener fails the caller decides
(the bot serves the file without verification and tells the owner).
Stored entry: {"domain": "example.com", "api": "<encrypted key>", "on": True, "tut": "<tutorial video link or empty>"}
Every shortener can have its own tutorial video; the video shown is the one of the shortener that made the link.
"""
import asyncio
import logging
import time
from typing import Awaitable, Callable, Dict, List, Optional, Tuple

from core.crypto import dec, enc

log = logging.getLogger(__name__)

FAILOVER, ROTATE = "failover", "rotate"
MODES = (FAILOVER, ROTATE)
COOLDOWN_SECS = 300
CALL_TIMEOUT = 8
MAIN_MAX = 5
SCOPE = "main"

_down: Dict[Tuple[str, str], float] = {}
_turn: Dict[str, int] = {}


def norm_mode(value) -> str:
    return value if value in MODES else FAILOVER


def next_mode(value) -> str:
    return ROTATE if norm_mode(value) == FAILOVER else FAILOVER


def mode_label(value) -> str:
    return "🔁 failover" if norm_mode(value) == FAILOVER else "🎲 rotate"


def clean(entries) -> List[dict]:
    out = []
    for e in entries or []:
        if isinstance(e, dict) and str(e.get("domain") or "").strip():
            out.append({"domain": str(e["domain"]).strip().lower(), "api": str(e.get("api") or ""), "on": bool(e.get("on", True)),
                        "tut": str(e.get("tut") or "").strip()})
    return out


def usable(entries) -> List[dict]:
    """Switched on, with a domain and a key."""
    return [e for e in clean(entries) if e["on"] and e["api"]]


def has_domain(entries, domain: str) -> bool:
    return any(e["domain"] == (domain or "").strip().lower() for e in clean(entries))


def plain_key(entry: dict) -> str:
    return dec(entry.get("api") or "")


def mark_down(scope: str, domain: str, now: Optional[float] = None):
    _down[(scope, domain)] = (now or time.time()) + COOLDOWN_SECS
    if len(_down) > 2000:
        t = time.time()
        for k in [k for k, v in _down.items() if v < t]:
            _down.pop(k, None)


def mark_up(scope: str, domain: str):
    _down.pop((scope, domain), None)


def down_left(scope: str, domain: str, now: Optional[float] = None) -> int:
    return max(int(_down.get((scope, domain), 0) - (now or time.time())), 0)


def order(scope: str, entries, mode: str, now: Optional[float] = None, advance: bool = True) -> List[dict]:
    live = usable(entries)
    if not live:
        return []
    if norm_mode(mode) == ROTATE and len(live) > 1:
        start = _turn.get(scope, 0) % len(live)
        if advance:
            _turn[scope] = start + 1
        live = live[start:] + live[:start]
    good = [e for e in live if not down_left(scope, e["domain"], now)]
    cooling = [e for e in live if down_left(scope, e["domain"], now)]
    return good + cooling


async def run(scope: str, entries, mode: str, call: Callable[[dict], Awaitable[Optional[str]]],
              now: Optional[float] = None) -> Tuple[Optional[str], Optional[str], List[str]]:
    """Tries the shorteners one by one. Returns (link or None, domain that worked, domains that failed)."""
    failed: List[str] = []
    for e in order(scope, entries, mode, now):
        try:
            link = await asyncio.wait_for(call(e), CALL_TIMEOUT + 4)
        except Exception as ex:
            log.warning("[%s] shortener %s failed: %s", scope, e["domain"], type(ex).__name__)
            link = None
        if link:
            mark_up(scope, e["domain"])
            return link, e["domain"], failed
        mark_down(scope, e["domain"], now)
        failed.append(e["domain"])
    return None, None, failed


def add_entry(entries, domain: str, plain: str, max_n: int = MAIN_MAX) -> Tuple[Optional[List[dict]], Optional[str]]:
    entries = clean(entries)
    if has_domain(entries, domain):
        return None, "that shortener is already in the list"
    if len(entries) >= max_n:
        return None, f"you can add {max_n} shorteners at most"
    return entries + [{"domain": domain.strip().lower(), "api": enc(plain), "on": True, "tut": ""}], None


def toggle_entry(entries, idx: int) -> Optional[List[dict]]:
    entries = clean(entries)
    if not 0 <= idx < len(entries):
        return None
    entries[idx]["on"] = not entries[idx]["on"]
    return entries


def remove_entry(entries, idx: int) -> Optional[List[dict]]:
    entries = clean(entries)
    if not 0 <= idx < len(entries):
        return None
    entries.pop(idx)
    return entries


def tut_for(entries, domain: str, default: str = "") -> str:
    """Tutorial video of one shortener (its own, else the default one)."""
    for e in clean(entries):
        if e["domain"] == (domain or "").strip().lower() and e["tut"]:
            return e["tut"]
    return default or ""


def set_tut(entries, domain: str, url: str) -> Optional[List[dict]]:
    """Sets (or clears with '') the tutorial video of one shortener. None when it no longer exists."""
    entries = clean(entries)
    for e in entries:
        if e["domain"] == (domain or "").strip().lower():
            e["tut"] = url or ""
            return entries
    return None


def render_list(entries, esc, sc) -> str:
    entries = clean(entries)
    if not entries:
        return sc("no shorteners added")
    lines = []
    for i, e in enumerate(entries, 1):
        mark = "✅" if e["on"] else "❌"
        cool = down_left(SCOPE, e["domain"])
        extra = f"  ⚠️ {sc('down')} {max(cool // 60, 1)}{sc('m')}" if cool and e["on"] else ""
        vid = "  🎥" if e["tut"] else ""
        lines.append(f"{i}. {mark} {esc(e['domain'])}{vid}{extra}")
    return "\n".join(lines)
