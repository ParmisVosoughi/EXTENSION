"""Exchange rates. USD->Toman is the *free-market* rate read live from tgju.org (manual override possible);
foreign cross rates come from open.er-api.com (static fallback). Nothing is silently hard-coded: every response says where the rate came from."""
import json, os, re, threading, time
import db
import fetcher as F

DEFAULT_USD_TOMAN = float(os.environ.get("PM_USD_TOMAN", 186400))   # tgju snapshot (Aug 2026) - used only if no live/manual rate exists
TTL, CROSS_TTL, RETRY = 1800, 6 * 3600, 300
STATIC = {"USD": 1, "EUR": 1.08, "GBP": 1.27, "CNY": .138, "JPY": .0067, "INR": .0119, "KRW": .00072, "RUB": .011, "SGD": .74, "MXN": .055,
          "ARS": .001, "BRL": .18, "THB": .029, "MYR": .22, "IDR": .000063, "PHP": .0175, "VND": .00004, "AED": .2723, "TRY": .025}
_lock = threading.Lock()

def _int(s):
    return int(re.sub(r"[^\d]", "", str(s).translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))) or 0)

def _tgju_html(t):
    m = re.search(r'data-market-nameslug="price_dollar_rl"[^>]*?data-price="([^"]+)"', t)
    return _int(m.group(1)) if m else 0

def _tgju_json(t):
    return _int(json.loads(t)["current"]["price_dollar_rl"]["p"])

def fetch_usd_toman():
    """-> (toman, source). Raises RuntimeError listing every failure."""
    errs = []
    for name, url, parse in (("tgju.org", "https://www.tgju.org/currency", _tgju_html), ("tgju ajax", "https://call3.tgju.org/ajax.json", _tgju_json)):
        try:
            st, txt = F.fetch(url, "fast", 8, True, direct=True)
            rial = parse(txt)
            if 100_000 < rial < 20_000_000:
                return rial / 10, name
            errs.append("%s: unexpected value %s" % (name, rial))
        except Exception as e:
            errs.append("%s: %s" % (name, str(e)[:80]))
    raise RuntimeError("; ".join(errs))

def get_usd_toman(refresh=False):
    """dict(value, source, ts, manual, stale)"""
    man = db.get_setting("usd_toman_manual")
    if man:
        return dict(value=float(man), source="manual", ts=time.time(), manual=True, stale=False)
    with _lock:
        c = db.get_setting("usd_toman_auto") or {}
        age = time.time() - c.get("ts", 0)
        if c and age < TTL and not refresh:
            return dict(value=c["value"], source=c["source"], ts=c["ts"], manual=False, stale=False)
        if time.time() - (db.get_setting("usd_toman_fail") or 0) > RETRY or refresh:
            try:
                v, src = fetch_usd_toman()
                c = dict(value=v, source=src, ts=time.time())
                db.set_setting("usd_toman_auto", c)
                return dict(c, manual=False, stale=False)
            except Exception as e:
                db.set_setting("usd_toman_fail", time.time()); print("[pricemind] USD rate fetch failed:", e, flush=True)
        if c:
            return dict(value=c["value"], source=c["source"] + " (stale)", ts=c["ts"], manual=False, stale=True)
    return dict(value=DEFAULT_USD_TOMAN, source="built-in default (set your rate in Settings)", ts=0, manual=False, stale=True)

def cross_rates():
    """USD per 1 unit of each currency."""
    c = db.get_setting("cross_rates") or {}
    if not c or time.time() - c.get("ts", 0) > CROSS_TTL:
        if time.time() - (db.get_setting("cross_fail") or 0) > RETRY:
            try:
                st, txt = F.fetch("https://open.er-api.com/v6/latest/USD", "fast", 8, True)
                r = json.loads(txt)["rates"]
                c = dict(ts=time.time(), r={k: 1 / v for k, v in r.items() if isinstance(v, (int, float)) and v > 0})
                db.set_setting("cross_rates", c)
            except Exception as e:
                db.set_setting("cross_fail", time.time()); print("[pricemind] cross-rate fetch failed (using static):", e, flush=True)
    out = dict(STATIC); out.update(c.get("r") or {})
    out.update(json.loads(os.environ.get("PM_FX_JSON", "{}")))
    return out

def snapshot(refresh=False):
    u = get_usd_toman(refresh)
    return dict(usd_toman=u["value"], source=u["source"], ts=u["ts"], manual=u["manual"], stale=u["stale"], cross=cross_rates())

def convert(v, cur, snap):
    """-> (usd, toman). Iranian currencies convert directly (no dependence on the dollar rate)."""
    t = snap["usd_toman"]
    if cur == "IRT":
        return v / t, v
    if cur == "IRR":
        return v / 10 / t, v / 10
    r = snap["cross"].get(cur)
    if r is None:
        raise ValueError("no FX rate for currency %s" % cur)
    return v * r, v * r * t

def public(snap):
    t = snap["usd_toman"]
    return dict(usd_toman=t, source=snap["source"], ts=snap["ts"], manual=snap["manual"], stale=snap["stale"],
                rates_rial={c: round(snap["cross"].get(c, 0) * t * 10) for c in ("USD", "EUR", "GBP", "CNY", "AED", "RUB", "INR", "JPY", "TRY") if c == "USD" or snap["cross"].get(c)})
