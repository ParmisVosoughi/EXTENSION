"""Turn market pages (from the user's browser, or fetched server-side) into matched, normalised offers."""
import json, os, re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import quote, quote_plus
import fetcher as F
from extract import API_HANDLERS, extract_html
from markets import MARKETS, BY_KEY

USD_TOMAN = float(os.environ.get("PM_USD_TOMAN", 60850))
# USD per 1 unit of currency (approximate; override with PM_FX_JSON='{"CNY":0.139}')
RATES = {"USD": 1, "EUR": 1.08, "GBP": 1.27, "CNY": .138, "JPY": .0067, "INR": .0119, "KRW": .00072, "RUB": .011, "SGD": .74,
         "MXN": .055, "ARS": .001, "BRL": .18, "THB": .029, "MYR": .22, "IDR": .000063, "PHP": .0175, "VND": .00004,
         "IRT": 1 / USD_TOMAN, "IRR": 1 / (USD_TOMAN * 10)}
RATES.update(json.loads(os.environ.get("PM_FX_JSON", "{}")))
PER_MARKET = int(os.environ.get("PM_PER_MARKET", 5))
TIMEOUT = int(os.environ.get("PM_FETCH_TIMEOUT", 20))
TOTAL_TIMEOUT = int(os.environ.get("PM_TOTAL_TIMEOUT", 240))
WORKERS = int(os.environ.get("PM_WORKERS", 8))

_DIG = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
COLORS = {"black", "white", "silver", "gray", "grey", "blue", "green", "red", "gold", "pink", "purple", "titanium", "violet", "yellow",
          "orange", "navy", "cream", "beige", "midnight", "starlight", "graphite", "phantom", "lavender", "mint", "bronze", "coral"}
VARIANTS = {"ultra", "plus", "pro", "max", "mini", "fe", "lite", "edge", "fold", "flip", "air", "note", "turbo"}
ACCESSORY = {"case", "cover", "protector", "glass", "charger", "cable", "strap", "holder", "skin", "tempered", "adapter",
             "کیف", "کاور", "گلس", "محافظ", "قاب", "شارژر", "کابل", "هولدر", "بند"}
FA2EN = {"سامسونگ": "samsung", "اپل": "apple", "آیفون": "iphone", "ایفون": "iphone", "شیائومی": "xiaomi", "هوآوی": "huawei", "هواوی": "huawei",
         "گوگل": "google", "پیکسل": "pixel", "نوکیا": "nokia", "ایسوس": "asus", "لنوو": "lenovo", "ایسر": "acer", "ریلمی": "realme",
         "وان‌پلاس": "oneplus", "سونی": "sony", "گلکسی": "galaxy", "ردمی": "redmi", "پوکو": "poco", "اولترا": "ultra", "پرو": "pro",
         "مکس": "max", "پلاس": "plus", "مینی": "mini", "ایر": "air", "لپ‌تاپ": "laptop", "مک‌بوک": "macbook", "ایرپاد": "airpods"}

def tokens(s, drop_colors=False):
    s = s.lower().translate(_DIG)
    s = re.sub(r"(\d+)\s*(گیگابایت|گیگ)", r"\1gb", s)
    s = re.sub(r"(\d+)\s*(ترابایت|ترا)", r"\1tb", s)
    s = re.sub(r"(\d+)\s*(gb|tb|mb|mah|hz|inch|mm|w)\b", r"\1\2", s)
    t = {FA2EN.get(x, x) for x in re.findall(r"[a-z0-9]+|[\u0600-\u06ff\u200c]+", s)}
    return ((t - COLORS) or t) if drop_colors else t

def match(query, title, fa=False):
    q, t = tokens(query, True), tokens(title)
    if not q:
        return 0, None
    if (t & ACCESSORY) - tokens(query):
        return 0, None
    qv, tv = q & VARIANTS, t & VARIANTS
    if qv - t or (tv - qv):
        return 0, None
    score = len(q & t) / len(q)
    for x in {x for x in q if re.search(r"\d", x)}:
        base = re.match(r"^(\d+)(gb|tb)$", x)
        if x not in t and not (base and base.group(1) in t):
            return score, None
    if score < (0.4 if fa else 0.5):
        return score, None
    lab = "confirmed" if score >= .8 else "probable" if score >= .6 else "unverified"
    return score, (lab, {"confirmed": "All query tokens incl. model/capacity found in title",
                         "probable": "Most query tokens found in title", "unverified": "Partial title match only"}[lab])

def to_usd(v, cur):
    r = RATES.get(cur)
    if r is None:
        raise ValueError("no FX rate for currency %s" % cur)
    return v * r

def ladder(query):
    """Search strings, most specific first: no colours, then also no capacity."""
    core = " ".join(w for w in query.split() if w.lower() not in COLORS) or query
    short = " ".join(w for w in core.split() if not re.fullmatch(r"\d+\s*(gb|tb)", w, re.I)) or core
    out = []
    for x in (core, short):
        if x not in out:
            out.append(x)
    return out

def url_for(m, q):
    return m["search"].format(q=quote(q), qp=quote_plus(q), qd=quote("-".join(q.split())))

def search_url(m, query):
    return url_for(m, ladder(query)[0])

def finish(m, raw, query):
    offers = []
    for r in raw:
        score, mt = match(query, r["title"], m["fa"])
        if not mt:
            continue
        try:
            usd = to_usd(r["price"], r["currency"])
        except ValueError:
            continue
        offers.append(dict(marketplace=m["name"], key=m["key"], seller=r.get("seller") or m["name"], title=r["title"], url=r["url"],
                           image=r.get("image", ""), price_orig=r["price"], currency=r["currency"], price_usd=round(usd, 4),
                           price=round(usd * USD_TOMAN / 1e6, 3), match=mt[0], why=mt[1], src_ts=r.get("ts"), _s=score))
    if not offers:
        sample = "; ".join(x["title"][:40] for x in raw[:2])
        raise RuntimeError("page parsed (%d products, e.g. %s) but none matched '%s'" % (len(raw), sample, query))
    offers.sort(key=lambda o: -o["_s"])
    for o in offers:
        o.pop("_s")
    return offers[:PER_MARKET]

def page_reason(m, status, html):
    t = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    title = re.sub(r"\s+", " ", t.group(1)).strip()[:70] if t else "-"
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "debug")
    try:
        os.makedirs(path, exist_ok=True)
        open(os.path.join(path, m["key"] + ".html"), "w", encoding="utf-8").write(html)
    except OSError:
        pass
    kind = "blocked by anti-bot" if F.looks_blocked(status, html) else "no product/price found"
    return "%s (HTTP %s, title '%s', %d bytes, saved backend/debug/%s.html)" % (kind, status, title, len(html), m["key"])

def api_raw(m, query):
    tpls, handler = API_HANDLERS[m["api"]]
    last = None
    for q in ladder(query):
        for tpl in tpls:
            try:
                st, txt = F.fetch(tpl.format(q=quote(q)), "fast", TIMEOUT, True)
                raw = [r for r in handler(txt, "") if match(query, r["title"], m["fa"])[1]]
                if raw:
                    return raw, None
                last = "API %s: HTTP %s, no matching products" % (tpl.split("/")[2], st)
            except Exception as e:
                last = "API %s: %s" % (tpl.split("/")[2], str(e)[:120])
    return [], last

def from_page(m, query, page):
    """page = {url, status, html, trace} supplied by the browser."""
    html, st = page.get("html") or "", int(page.get("status") or 0)
    trace = page.get("trace") or ""
    if not html.strip():
        raise F.FetchError("browser could not load the page (%s)" % (trace or "no HTML received"))
    raw = extract_html(html, m, page.get("url") or url_for(m, query))
    if not raw:
        raise RuntimeError("%s | browser: %s" % (page_reason(m, st, html), trace))
    return finish(m, raw, query)

def scrape_market(m, query):
    """Server-side only (CLI / fallback): fetch with Scrapling and extract."""
    raw, last = [], None
    if m.get("api"):
        raw, last = api_raw(m, query)
    if not raw:
        reasons = []
        for mode in (m["mode"], "stealth" if m["mode"] == "fast" else "fast"):
            for q in ladder(query):
                try:
                    st, html = F.fetch(url_for(m, q), mode, TIMEOUT)
                except F.FetchError as e:
                    reasons.append("%s: %s" % (mode, e))
                    if F.is_network_error(e):
                        raise F.FetchError(" || ".join(reasons) + " | check VPN/proxy (PM_PROXY or backend/proxy.txt)")
                    break
                raw = extract_html(html, m, url_for(m, q))
                if raw:
                    break
                reasons.append("%s: %s" % (mode, page_reason(m, st, html)))
            if raw:
                break
        if not raw:
            raise RuntimeError(" || ".join(reasons) + (" | " + last if last else ""))
    return finish(m, raw, query)

def classify(msg):
    """blocked = site filtered/anti-bot/not loadable (turn on VPN); no_match = page ok but product absent; parse = layout unknown."""
    m = (msg or "").lower()
    if "could not load" in m or "no page received" in m or F.is_network_error(msg) or "fetch failed" in m:
        return "unreachable"
    if "blocked by anti-bot" in m or "403" in m or "access denied" in m:
        return "blocked"
    if "none matched" in m or "no matching products" in m:
        return "no_match"
    return "parse"

def run_markets(ms, query, worker):
    offers, failed, done = [], [], set()
    ex = ThreadPoolExecutor(max_workers=WORKERS)
    def job(m):
        try:
            return m, worker(m), None
        except Exception as e:
            return m, None, str(e) or type(e).__name__
    futs = [ex.submit(job, m) for m in ms]
    try:
        for f in as_completed(futs, timeout=TOTAL_TIMEOUT):
            m, res, err = f.result()
            done.add(m["key"])
            if res:
                offers += res
            else:
                failed.append(dict(market=m["name"], key=m["key"], reason=err, kind=classify(err), url=search_url(m, query)))
    except Exception:
        pass
    for m in ms:
        if m["key"] not in done:
            failed.append(dict(market=m["name"], key=m["key"], reason="timeout (total limit %ss)" % TOTAL_TIMEOUT, kind="timeout", url=search_url(m, query)))
    ex.shutdown(wait=False, cancel_futures=True)
    order = {m["key"]: i for i, m in enumerate(MARKETS)}
    failed.sort(key=lambda x: order[x["key"]])
    offers.sort(key=lambda o: (order[o["key"]], o["price_usd"]))
    return offers, failed

def scrape_all(query, keys=None):
    ms = [BY_KEY[k] for k in keys] if keys else MARKETS
    return run_markets(ms, query, lambda m: scrape_market(m, query))

def ingest(query, pages, keys=None):
    """pages: {market_key: {url,status,html,trace}} from the browser. API markets use their JSON API first."""
    ms = [BY_KEY[k] for k in keys] if keys else MARKETS
    def worker(m):
        err = None
        if m.get("api"):
            raw, err = api_raw(m, query)
            if raw:
                return finish(m, raw, query)
        pg = pages.get(m["key"])
        if not pg:
            raise F.FetchError("no page received from the browser" + (" | " + err if err else ""))
        try:
            return from_page(m, query, pg)
        except Exception as e:
            raise type(e)(str(e) + (" | " + err if err else ""))
    return run_markets(ms, query, worker)
