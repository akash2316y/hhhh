"""
Protect API (masked verification links).

The owner sets, in /settings -> shortener settings:
    🛠 protect url      the Protect API host, e.g. https://guard.example.com   ('/protect' is the default path)
    🔑 protect api key  the key (mk_...) made in the Protect API's admin dashboard. It is sent as the `X-API-Key`
                        header. Keys expire / can be revoked there, the bot then shows the API's own message.
    🛡 protect mode     ON: verification links (and /short) are masked through the Protect API.
                        Protect mode and shortener mode are mutually exclusive, like in the clone bot.

Request:  POST <url>/protect   {"url", "shortener_domain", "shortener_api"}   header X-API-Key: <key>
Response: {"status": "success", "url": "<masked link>"}   or   {"status": "error", "message": "..."}
"""
import json
import logging
from urllib.parse import urlparse, urlunparse

import aiohttp

from config import PROTECT_API_KEY, PROTECT_API_URL
from core import multishort as ms
from core.crypto import dec
from core.shortener import is_public_domain, shorten
from database.database import kingdb

log = logging.getLogger(__name__)
SCOPE = "main:protect"
last_error = [""]                                           # shown in the owner alert


class ProtectError(Exception):
    """The Protect API (or its configuration) could not produce a masked link."""


def endpoint(url: str) -> str:
    """The owner may save just the host; '/protect' is the default path."""
    parsed = urlparse((url or "").strip())
    path = parsed.path.rstrip("/") or "/protect"
    return urlunparse(parsed._replace(path=path, params="", query="", fragment=""))


def validate_protect_url(url: str):
    """Error text for a Protect API URL typed by the owner, or None when it is fine."""
    url = (url or "").strip()
    if not url or len(url) > 300 or any(c.isspace() for c in url):
        return "send one link without spaces (max 300 characters)"
    try:
        p = urlparse(url)
        host = p.hostname
    except ValueError:
        return "that link isn't valid"
    if p.scheme not in ("http", "https") or not host:
        return "the link must start with http:// or https://"
    if p.username is not None or p.password is not None:
        return "don't put a username or password inside the link"
    return None


def validate_protect_key(key: str):
    key = (key or "").strip()
    if not 8 <= len(key) <= 200 or any(c.isspace() for c in key):
        return "a protect api key is 8-200 characters without spaces"
    return None


def host_only(url: str) -> str:
    """Shown instead of the full URL (it may carry a token in the path)."""
    p = urlparse(url or "")
    return f"{p.scheme}://{p.hostname}/…" if p.hostname else ""


def parse_response(data) -> str:
    if not isinstance(data, dict):
        raise ProtectError("Protect API returned an invalid response")
    link = data.get("url")
    if data.get("status") != "success" or not link or not str(link).startswith(("http://", "https://")):
        raise ProtectError(str(data.get("message") or "Protect API did not return a masked URL")[:200])
    return str(link)


async def settings() -> tuple:
    """(api url, api key) - database first, environment as fallback."""
    cfg = await kingdb.get_cfg()
    url = (cfg.get("protect_url") or PROTECT_API_URL or "").strip()
    key = dec(cfg.get("protect_key") or "") or PROTECT_API_KEY or ""
    return url, key.strip()


async def configured() -> bool:
    url, key = await settings()
    return bool(url and key)


async def _post(session, ep: str, payload: dict, headers: dict) -> dict:
    async with session.post(ep, json=payload, headers=headers) as r:
        if r.status == 405 and not ep.rstrip("/").endswith("/protect"):
            return await _post(session, ep.rstrip("/") + "/protect", payload, headers)
        text = await r.text()
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if r.status >= 400:
            msg = data.get("message") if isinstance(data, dict) else None
            raise ProtectError(str(msg or f"HTTP {r.status}: {text[:150]}")[:200])
        return data



# ---- speed: reuse one connection pool (TLS keep-alive + DNS cache to the Protect API) and remember checked domains
_conn = [None]
_dom_ok = {}                       # domain -> time it was checked as public (a domain does not change often)
DOMAIN_TTL = 600


def _session_kwargs() -> dict:
    try:
        if _conn[0] is None or _conn[0].closed:
            _conn[0] = aiohttp.TCPConnector(limit=20, ttl_dns_cache=300, keepalive_timeout=60)
        return {"connector": _conn[0], "connector_owner": False}
    except Exception:              # (e.g. no running loop, or a test double) -> normal one-shot session
        return {}


async def _public_domain(domain: str) -> bool:
    import time as _t
    if _t.monotonic() - _dom_ok.get(domain, -DOMAIN_TTL) < DOMAIN_TTL:
        return True
    ok = await is_public_domain(domain)
    if ok:
        _dom_ok[domain] = _t.monotonic()
    return ok

async def create_masked_link(api: str, api_key: str, url: str, domain: str, key: str) -> str:
    """POST to the Protect API. Raises ProtectError on any problem (the message of the API is kept)."""
    if not api:
        raise ProtectError("the protect api url is not set")
    if not api_key:
        raise ProtectError("the protect api key is not set")
    if not await _public_domain(domain):
        raise ProtectError("the shortener domain is not a valid public domain")
    payload = {"url": url, "shortener_domain": domain, "shortener_api": key}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30), **_session_kwargs()) as session:
            data = await _post(session, endpoint(api), payload, {"X-API-Key": api_key})
    except ProtectError:
        raise
    except Exception as e:
        raise ProtectError(f"Protect API unreachable ({type(e).__name__})") from e
    return parse_response(data)


async def link_through(url: str, use_protect: bool):
    """One link for `url` through the owner's shorteners (failover / rotate).
    Protect on -> every shortener is tried through the Protect API, off -> plain shortener.
    Returns (link or None, domain that worked or None, problem text)."""
    cfg = await kingdb.get_cfg()
    entries, mode = cfg.get("shorteners"), cfg.get("shortener_mode")
    if not ms.usable(entries):
        return None, None, "no shortener with a domain and api key"
    if not use_protect:
        link, used, failed = await ms.run(ms.SCOPE, entries, mode,
                                          lambda e: shorten(e["domain"], ms.plain_key(e), url, timeout=ms.CALL_TIMEOUT))
        return link, used, ("" if link else "shortener failed (" + ", ".join(failed) + ")")
    api, api_key = await settings()
    errors = []

    async def via_protect(e):
        try:
            return await create_masked_link(api, api_key, url, e["domain"], ms.plain_key(e))
        except ProtectError as ex:
            errors.append(str(ex))
            raise

    link, used, _ = await ms.run(SCOPE, entries, mode, via_protect)
    if link:
        last_error[0] = ""
        return link, used, ""
    last_error[0] = errors[-1] if errors else "protect link failed"
    log.warning("protect link failed: %s", last_error[0])
    return None, None, last_error[0]


async def http_up(timeout: float = 5.0) -> bool:
    """True when the Protect API host answers (any HTTP status)."""
    api, _ = await settings()
    if not api:
        return False
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as s:
            async with s.get(endpoint(api)):
                return True
    except Exception:
        return False
