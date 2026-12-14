"""Exchange rates. All rates are the *free-market* rates read live from tgju.org every few seconds (manual USD override possible);
foreign cross rates come from open.er-api.com (static fallback). Nothing is silently hard-coded: every response says where the rate came from."""
import json, os, re, threading, time
import db
import fetcher as F

DEFAULT_USD_TOMAN = float(os.environ.get("PM_USD_TOMAN", 186400))   # tgju snapshot (Aug 2026) - used only if no live/manual rate exists
TTL, CROSS_TTL, RETRY = 1800, 6 * 3600, 300
POLL_SEC = float(os.environ.get("PM_FX_POLL", 10))   # live tgju polling period (0 = off)
LIVE_FRESH = 90                                       # a live reading younger than this is "live"
STATIC = {"USD": 1, "EUR": 1.08, "GBP": 1.27, "CNY": .138, "JPY": .0067, "INR": .0119, "KRW": .00072, "RUB": .011, "SGD": .74, "MXN": .055,
          "ARS": .001, "BRL": .18, "THB": .029, "MYR": .22, "IDR": .000063, "PHP": .0175, "VND": .00004, "AED": .2723, "TRY": .025,
          "CAD": .73, "AUD": .65, "CHF": 1.12, "SAR": .2666, "KWD": 3.25, "IQD": .00076}
TGJU = {"USD": "price_dollar_rl", "EUR": "price_eur", "GBP": "price_gbp", "AED": "price_aed", "TRY": "price_try", "CNY": "price_cny",
        "CAD": "price_cad", "AUD": "price_aud", "CHF": "price_chf", "JPY": "price_jpy", "RUB": "price_rub", "INR": "price_inr",
        "SAR": "price_sar", "KWD": "price_kwd", "IQD": "price_iqd"}
GOLD = {"GOLD18": "geram18", "COIN": "sekee", "MESGHAL": "mesghal"}   # Rial per gram / per coin / per mesghal (info tiles, not used for conversion)
_lock = threading.Lock()
_live = dict(ts=0, rates={}, extras={}, pct={}, source="")
_hist_init = False
_poller = None

def _int(s):
    return int(re.sub(r"[^\d]", "", str(s).translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))) or 0)

def _flt(s):
    try:
        return float(re.sub(r"[^\d.\-]", "", str(s).translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٫", "0123456789."))) or "nan")
    except ValueError:
        return float("nan")

def _tgju_html_all(t):
    """-> {slug: (rial, pct|None)} from the tgju.org/currency page markup."""
    out = {}
    for m in re.finditer(r'data-market-nameslug="([a-z0-9_]+)"[^>]*?data-price="([^"]+)"', t):
        v = _int(m.group(2))
        if v: out.setdefault(m.group(1), (v, None))
    return out

def _tgju_json_all(t):
    cur = json.loads(t)["current"]
    out = {}
    for slug, d in cur.items():
        if not isinstance(d, dict) or "p" not in d: continue
        v = _int(d["p"])
        if not v: continue
        pct = _flt(d.get("dp"))
        if pct == pct:
            pct = -abs(pct) if str(d.get("dt", "")).lower() in ("low", "down") else abs(pct)
        else:
            pct = None
        out[slug] = (v, pct)
    return out

def _tgju_html(t):
    return _tgju_html_all(t).get("price_dollar_rl", (0,))[0]

def _tgju_json(t):
    return _tgju_json_all(t).get("price_dollar_rl", (0,))[0]

def _sane(code, rial, usd_rial, ref):
    """Accept a tgju reading only if it is consistent with the reference cross rate (handles tgju quoting 100 units for some currencies)."""
    if not (rial > 0 and usd_rial > 0 and ref):
        return None
    ratio = (rial / usd_rial) / ref
    for f in (1, 100, .01):
        if .6 < ratio * f < 1.7:
            return rial * f
    return None

def fetch_all():
    """-> ({slug: (rial, pct)}, source). Raises RuntimeError listing every failure."""
    errs = []
    for name, url, parse in (("tgju ajax", "https://call3.tgju.org/ajax.json", _tgju_json_all), ("tgju.org", "https://www.tgju.org/currency", _tgju_html_all)):
        try:
            st, txt = F.fetch(url, "fast", 8, True, direct=True)
            d = parse(txt)
            u = d.get("price_dollar_rl", (0,))[0]
            if 100_000 < u < 20_000_000:
                return d, name
            errs.append("%s: unexpected value %s" % (name, u))
        except Exception as e:
            errs.append("%s: %s" % (name, str(e)[:80]))
    raise RuntimeError("; ".join(errs))

def fetch_usd_toman():
    """-> (toman, source). Raises RuntimeError listing every failure."""
    d, src = fetch_all()
    return d["price_dollar_rl"][0] / 10, src

# ---------------- live state + history ----------------
def _ensure_hist():
    global _hist_init
    if _hist_init: return
    with db.conn() as c:
        c.execute("CREATE TABLE IF NOT EXISTS fx_history(ts REAL, code TEXT, rial REAL)")
        c.execute("CREATE INDEX IF NOT EXISTS ix_fxh ON fx_history(code, ts)")
    _hist_init = True

_last_w = {}
def _store(ts, code, rial):
    _ensure_hist()
    l = _last_w.get(code)
    if l is None:
        with db.conn() as c:
            r = c.execute("SELECT ts, rial FROM fx_history WHERE code=? ORDER BY ts DESC LIMIT 1", (code,)).fetchone()
        l = (r["ts"], r["rial"]) if r else (0, 0)
    if rial != l[1] or ts - l[0] > 300:
        with db._lock, db.conn() as c:
            c.execute("INSERT INTO fx_history(ts,code,rial) VALUES(?,?,?)", (ts, code, rial))
        _last_w[code] = (ts, rial)
    else:
        _last_w[code] = l

def poll_once():
    """Read tgju now, update the live state and the history. -> True on success."""
    d, src = fetch_all()
    now = time.time()
    usd = d["price_dollar_rl"][0]
    ref = {c: (STATIC.get(c) or 0) for c in TGJU}
    try:
        for k, v in ((db.get_setting("cross_rates") or {}).get("r") or {}).items():
            if k in ref: ref[k] = v
    except Exception:
        pass
    rates, pct = {"USD": float(usd)}, {}
    if d["price_dollar_rl"][1] is not None: pct["USD"] = d["price_dollar_rl"][1]
    for code, slug in TGJU.items():
        if code == "USD" or slug not in d: continue
        v = _sane(code, d[slug][0], usd, ref.get(code))
        if v:
            rates[code] = v
            if d[slug][1] is not None: pct[code] = d[slug][1]
    extras = {k: d[s][0] for k, s in GOLD.items() if s in d}
    with _lock:
        _live.update(ts=now, rates=rates, extras=extras, pct=pct, source=src)
    db.set_setting("usd_toman_auto", dict(value=usd / 10, source=src, ts=now))
    for c, v in rates.items(): _store(now, c, v)
    for c, v in extras.items(): _store(now, c, v)
    return True

def _loop():
    backfilled = False
    while True:
        try:
            poll_once()
            if not backfilled:
                backfilled = True
                try: backfill("USD")
                except Exception as e: print("[pricemind] FX backfill skipped:", str(e)[:100], flush=True)
        except Exception as e:
            print("[pricemind] live FX poll failed:", str(e)[:160], flush=True)
        time.sleep(max(3, POLL_SEC))

def ensure_poller():
    """Start the background tgju poller once (no-op when PM_FX_POLL=0)."""
    global _poller
    if POLL_SEC <= 0 or _poller is not None: return
    _poller = threading.Thread(target=_loop, daemon=True, name="fx-poller"); _poller.start()

def backfill(code="USD", slug=None):
    """Best-effort import of daily closes from tgju so the chart is not empty on day one. Silent if the format differs."""
    _ensure_hist()
    slug = slug or TGJU[code]
    with db.conn() as c:
        first = c.execute("SELECT MIN(ts) m, COUNT(*) n FROM fx_history WHERE code=?", (code,)).fetchone()
    if first["n"] > 20: return 0
    st, txt = F.fetch("https://api.tgju.org/v1/market/indicator/summary-table-data/" + slug, "fast", 10, True, direct=True)
    rows = json.loads(txt).get("data") or []
    import datetime as dt
    n = 0
    for r in rows:
        try:
            day = next((x for x in r if isinstance(x, str) and re.fullmatch(r"(19|20)\d\d[/-]\d\d[/-]\d\d", x.strip())), None)
            if not day: continue
            y, m_, d_ = (int(p) for p in re.split(r"[/-]", day.strip()))
            ts = dt.datetime(y, m_, d_, 12, tzinfo=dt.timezone.utc).timestamp()
            v = _int(r[3]) if len(r) > 3 else 0
            if v and 100_000 < v < 20_000_000 and (not first["m"] or ts < first["m"] - 3600):
                with db._lock, db.conn() as c:
                    c.execute("INSERT INTO fx_history(ts,code,rial) VALUES(?,?,?)", (ts, code, v))
                n += 1
        except Exception:
            continue
    return n

def history(code, days=30, points=300):
    """-> [[ts, rial], ...] real stored readings (downsampled)."""
    _ensure_hist()
    since = time.time() - days * 86400
    with db.conn() as c:
        rows = c.execute("SELECT ts, rial FROM fx_history WHERE code=? AND ts>=? ORDER BY ts", (code, since)).fetchall()
    out = [[r["ts"], r["rial"]] for r in rows]
    if len(out) > points:
        step = len(out) / points
        out = [out[min(len(out) - 1, int(i * step))] for i in range(points)] + [out[-1]]
    return out

def change_pct(code, hours=24):
    """% change over the last `hours` from stored history (None if history is shorter than half of that)."""
    _ensure_hist()
    now = time.time()
    with db.conn() as c:
        old = c.execute("SELECT ts, rial FROM fx_history WHERE code=? AND ts<=? ORDER BY ts DESC LIMIT 1", (code, now - hours * 3600)).fetchone()
        if not old:
            old = c.execute("SELECT ts, rial FROM fx_history WHERE code=? ORDER BY ts LIMIT 1", (code,)).fetchone()
            if not old or now - old["ts"] < hours * 1800: return None
        cur = c.execute("SELECT rial FROM fx_history WHERE code=? ORDER BY ts DESC LIMIT 1", (code,)).fetchone()
    return (cur["rial"] / old["rial"] - 1) * 100 if cur and old["rial"] else None

def sparks(days=7, n=24):
    out = {}
    for c in list(TGJU) + list(GOLD):
        h = history(c, days, n)
        if len(h) >= 2: out[c] = [round(x[1]) for x in h]
    return out

def get_usd_toman(refresh=False):
    """dict(value, source, ts, manual, stale, live)"""
    man = db.get_setting("usd_toman_manual")
    if man:
        return dict(value=float(man), source="manual", ts=time.time(), manual=True, stale=False, live=False)
    with _lock:
        lv = dict(_live)
    if lv["rates"].get("USD") and time.time() - lv["ts"] < LIVE_FRESH and not refresh:
        return dict(value=lv["rates"]["USD"] / 10, source=lv["source"], ts=lv["ts"], manual=False, stale=False, live=True)
    c = db.get_setting("usd_toman_auto") or {}
    age = time.time() - c.get("ts", 0)
    if c and age < TTL and not refresh and POLL_SEC <= 0:
        return dict(value=c["value"], source=c["source"], ts=c["ts"], manual=False, stale=False, live=False)
    if refresh or time.time() - (db.get_setting("usd_toman_fail") or 0) > RETRY:
        try:
            poll_once()
            with _lock:
                lv = dict(_live)
            return dict(value=lv["rates"]["USD"] / 10, source=lv["source"], ts=lv["ts"], manual=False, stale=False, live=True)
        except Exception as e:
            db.set_setting("usd_toman_fail", time.time()); print("[pricemind] USD rate fetch failed:", e, flush=True)
    if c:
        return dict(value=c["value"], source=c["source"] + " (stale)", ts=c["ts"], manual=False, stale=True, live=False)
    return dict(value=DEFAULT_USD_TOMAN, source="built-in default (set your rate in Settings)", ts=0, manual=False, stale=True, live=False)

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
    with _lock:
        lv = dict(_live)
    u = lv["rates"].get("USD")
    if u and time.time() - lv["ts"] < 6 * LIVE_FRESH:   # tgju's own cross rates beat the generic ones (they are the Iranian market's rates)
        for k, v in lv["rates"].items():
            if k != "USD": out[k] = v / u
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

ORDER = ("USD", "EUR", "GBP", "AED", "TRY", "CNY", "CAD", "AUD", "CHF", "JPY", "RUB", "INR", "SAR", "KWD", "IQD")

def public(snap):
    t = snap["usd_toman"]
    with _lock:
        lv = dict(_live)
    live = bool(lv["ts"]) and time.time() - lv["ts"] < LIVE_FRESH and not snap["manual"]
    rates = {}
    for c in ORDER:
        if c == "USD" or snap["cross"].get(c):
            r = snap["cross"].get(c, 1) * t * 10
            if c in lv["rates"] and live: r = lv["rates"][c] if c != "USD" else t * 10
            rates[c] = round(r)
    chg = {}
    for c in rates:
        v = lv["pct"].get(c) if live else None
        if v is None:
            try: v = change_pct(c, 24)
            except Exception: v = None
        if v is not None: chg[c] = round(v, 3)
    return dict(usd_toman=t, source=snap["source"], ts=snap["ts"], manual=snap["manual"], stale=snap["stale"], live=live,
                polled=lv["ts"], rates_rial=rates, changes=chg, extras=lv["extras"] if live else {})
