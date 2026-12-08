"""Network layer built on Scrapling. Returns (status, text). Raises FetchError with a readable reason."""
import os, shutil, subprocess, sys, threading
class FetchError(Exception):
    pass
_STEALTH_LOCK = threading.Semaphore(2)   # real browsers are heavy
PROXY = os.environ.get("PM_PROXY") or None   # e.g. http://127.0.0.1:10809
_INSTALL_LOCK = threading.Lock()
_install_state = {"done": False, "ok": False}
BLOCK_MARKERS = ("enter the characters you see", "api-services-support@amazon", "sorry, we just need to make sure", "to discuss automated access","captcha", "robot check", "are you a human", "access denied", "unusual traffic", "just a moment",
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

def _install_browser():
    """Install the Chromium used by Scrapling's StealthyFetcher (once)."""
    with _INSTALL_LOCK:
        if _install_state["done"]:
            return _install_state["ok"]
        _install_state["done"] = True
        cmds = ([[shutil.which("scrapling"), "install"]] if shutil.which("scrapling") else []) + \
               [[sys.executable, "-m", "patchright", "install", "chromium"], [sys.executable, "-m", "playwright", "install", "chromium"]]
        for c in cmds:
            try:
                print("[pricemind] browser missing -> running:", " ".join(c), flush=True)
                if subprocess.run(c, timeout=900).returncode == 0:
                    _install_state["ok"] = True
                    break
            except Exception as e:
                print("[pricemind] install failed:", e, flush=True)
        return _install_state["ok"]

def _body(page, raw=False):
    if raw:
        b = getattr(page, "body", b"")
        t = b.decode("utf-8", "replace") if isinstance(b, (bytes, bytearray)) else str(b or "")
        if t.strip():
            return t
    h = getattr(page, "html_content", None)
    if isinstance(h, str) and h:
        return h
    b = getattr(page, "body", b"")
    return b.decode("utf-8", "replace") if isinstance(b, (bytes, bytearray)) else str(b or "")

def fetch(url, mode="fast", timeout=25, raw=False):
    Fetcher, Stealthy = _load()
    kw = {"proxy": PROXY} if PROXY else {}
    def go():
        if mode == "stealth":
            with _STEALTH_LOCK:
                try:
                    return Stealthy.fetch(url, headless=True, network_idle=True, timeout=timeout * 1000, **kw)
                except TypeError:
                    return Stealthy.fetch(url, **kw)
        try:
            return Fetcher.get(url, impersonate="chrome", stealthy_headers=True, timeout=timeout, follow_redirects=True, **kw)
        except TypeError:
            return Fetcher.get(url, timeout=timeout, **kw)
    try:
        try:
            page = go()
        except Exception as e:
            if mode == "stealth" and "Executable doesn't exist" in str(e) and _install_browser():
                page = go()
            else:
                raise
    except FetchError:
        raise
    except Exception as e:
        msg = str(e)
        if "Executable doesn't exist" in msg:
            msg = "Chromium for Scrapling is not installed - run: scrapling install"
        raise FetchError("%s: %s" % (type(e).__name__, msg[:200])) from e
    return int(getattr(page, "status", 200) or 200), _body(page, raw)

def looks_blocked(status, text):
    low = text[:6000].lower()
    return status in (403, 429, 503) or any(m in low for m in BLOCK_MARKERS)
