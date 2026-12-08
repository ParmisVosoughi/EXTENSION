"""Network layer built on Scrapling. Returns (status, text). Raises FetchError with a readable reason."""
import threading
class FetchError(Exception):
    pass
_STEALTH_LOCK = threading.Semaphore(2)   # real browsers are heavy
BLOCK_MARKERS = ("captcha", "robot check", "are you a human", "access denied", "unusual traffic", "just a moment",
                 "verify you are", "px-captcha", "/sorry/", "enable javascript and cookies")

def _load():
    try:
        from scrapling.fetchers import Fetcher, StealthyFetcher
    except ImportError:
        try:
            from scrapling import Fetcher, StealthyFetcher
        except ImportError as e:
            raise FetchError("Scrapling is not installed (pip install 'scrapling[fetchers]' && scrapling install)") from e
    return Fetcher, StealthyFetcher

def _body(page):
    h = getattr(page, "html_content", None)
    if isinstance(h, str) and h:
        return h
    b = getattr(page, "body", b"")
    return b.decode("utf-8", "replace") if isinstance(b, (bytes, bytearray)) else str(b or "")

def fetch(url, mode="fast", timeout=25):
    Fetcher, Stealthy = _load()
    try:
        if mode == "stealth":
            with _STEALTH_LOCK:
                try:
                    page = Stealthy.fetch(url, headless=True, network_idle=True, timeout=timeout * 1000)
                except TypeError:
                    page = Stealthy.fetch(url)
        else:
            try:
                page = Fetcher.get(url, impersonate="chrome", stealthy_headers=True, timeout=timeout, follow_redirects=True)
            except TypeError:
                page = Fetcher.get(url, timeout=timeout)
    except FetchError:
        raise
    except Exception as e:
        raise FetchError("%s: %s" % (type(e).__name__, str(e)[:200])) from e
    return int(getattr(page, "status", 200) or 200), _body(page)

def looks_blocked(status, text):
    low = text[:6000].lower()
    return status in (403, 429, 503) or any(m in low for m in BLOCK_MARKERS)
