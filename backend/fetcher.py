"""Server-side fetching (used for JSON APIs and the CLI check). Scrapling when installed, urllib otherwise.
The dashboard normally supplies page HTML from the user's own browser (see /api/ingest)."""
import os, threading, urllib.request
from urllib.request import getproxies

class FetchError(Exception):
    pass

_STEALTH_LOCK = threading.Semaphore(2)
HERE = os.path.dirname(os.path.abspath(__file__))
BLOCK_MARKERS = ("enter the characters you see", "api-services-support@amazon", "sorry, we just need to make sure", "to discuss automated access",
                 "captcha", "robot check", "are you a human", "access denied", "unusual traffic", "just a moment", "attention required",
                 "verify you are", "px-captcha", "/sorry/", "enable javascript and cookies")
NET_MARKERS = ("Timeout", "DNSError", "SSLError", "Recv failure", "Connection was reset", "ConnectionError", "TLS connect", "URLError", "timed out", "Could not resolve")

def proxy_url(cfg):
    if not cfg or not cfg.get("enabled") or not cfg.get("host") or not cfg.get("port"):
        return None
    auth = ""
    if cfg.get("user"):
        from urllib.parse import quote as q
        auth = q(cfg["user"], safe="") + (":" + q(cfg.get("pass", ""), safe="") if cfg.get("pass") else "") + "@"
    return "%s://%s%s:%s" % ("socks5" if cfg.get("type") == "socks5" else "http", auth, cfg["host"], cfg["port"])

def proxy():
    """Proxy from Settings (dashboard) -> PM_PROXY env -> backend/proxy.txt -> OS/VPN system proxy."""
    try:
        import db
        p = proxy_url(db.get_setting("proxy"))
    except Exception:
        p = None
    p = p or os.environ.get("PM_PROXY")
    if not p:
        try:
            p = open(os.path.join(HERE, "proxy.txt"), encoding="utf-8").read().strip() or None
        except OSError:
            p = None
    if not p:
        g = getproxies()
        p = g.get("https") or g.get("http")
    if p and "://" not in p:
        p = "http://" + p
    return p

def is_network_error(msg):
    return any(m in str(msg) for m in NET_MARKERS)

def _scrapling():
    try:
        from scrapling.fetchers import Fetcher, StealthyFetcher
    except ImportError:
        try:
            from scrapling import Fetcher, StealthyFetcher
        except ImportError:
            return None
    return Fetcher, StealthyFetcher

def _body(page, raw=False):
    b = getattr(page, "body", b"")
    t = b.decode("utf-8", "replace") if isinstance(b, (bytes, bytearray)) else str(b or "")
    if raw and t.strip():
        return t
    h = getattr(page, "html_content", None)
    return h if isinstance(h, str) and h else t

def _urllib(url, timeout, direct=False):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
                                               "Accept": "text/html,application/json;q=0.9,*/*;q=0.8", "Accept-Language": "en-US,en;q=0.9,fa;q=0.8"})
    p = None if direct else proxy()
    if p and p.startswith("socks"):
        raise FetchError("SOCKS proxy needs Scrapling (pip install scrapling)")
    op = urllib.request.build_opener(urllib.request.ProxyHandler({"http": p, "https": p}) if p else urllib.request.ProxyHandler())
    try:
        with op.open(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:
        raise FetchError("%s: %s" % (type(e).__name__, str(e)[:200])) from e

def fetch(url, mode="fast", timeout=20, raw=False, direct=False):
    sc = _scrapling()
    if sc is None:
        return _urllib(url, timeout, direct)
    Fetcher, Stealthy = sc
    px = None if direct else proxy()
    kw = {"proxy": px} if px else {}
    try:
        if mode == "stealth":
            with _STEALTH_LOCK:
                try:   # real_chrome: use the Chrome installed on this PC (no browser download)
                    page = Stealthy.fetch(url, headless=True, real_chrome=True, network_idle=True, timeout=timeout * 1000, **kw)
                except TypeError:
                    page = Stealthy.fetch(url, **kw)
        else:
            try:
                page = Fetcher.get(url, impersonate="chrome", stealthy_headers=True, timeout=timeout, retries=2, follow_redirects=True, **kw)
            except TypeError:
                page = Fetcher.get(url, timeout=timeout, **kw)
    except Exception as e:
        msg = str(e)
        if "Executable doesn't exist" in msg or "Chrome" in msg and "not found" in msg:
            msg = "Chrome not found for server-side rendering (the dashboard renders pages in your own browser instead)"
        raise FetchError("%s: %s" % (type(e).__name__, msg[:200])) from e
    return int(getattr(page, "status", 200) or 200), _body(page, raw)

def looks_blocked(status, text):
    low = text[:6000].lower()
    return status in (403, 429, 503) or any(m in low for m in BLOCK_MARKERS)
