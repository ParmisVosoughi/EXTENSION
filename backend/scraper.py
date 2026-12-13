"""Turn market pages (from the user's browser, or fetched server-side) into matched, normalised offers."""
import json, os, re, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import quote, quote_plus
import fetcher as F
import fx
from bs4 import BeautifulSoup
from extract import API_HANDLERS, extract_html, from_jsonld, from_json_sellers, _json_blobs
from markets import MARKETS, BY_KEY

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
         "مکس": "max", "پلاس": "plus", "مینی": "mini", "ایر": "air", "لپ‌تاپ": "laptop", "مک‌بوک": "macbook", "ایرپاد": "airpods", "نمایشگر": "display", "ال‌سی‌دی": "lcd"}

def tokens(s, drop_colors=False):
    s = s.lower().translate(_DIG)
    s = re.sub(r"ال[\u200c\s]*سی[\u200c\s]*دی", "lcd", s)
    s = re.sub(r"تاچ", "touch", s)
    s = re.sub(r"(\d+)\s*(گیگابایت|گیگ)", r"\1gb", s)
    s = re.sub(r"(\d+)\s*(ترابایت|ترا)", r"\1tb", s)
    s = re.sub(r"(\d+)\s*(gb|tb|mb|mah|hz|inch|mm|w)\b", r"\1\2", s)
    t = {FA2EN.get(x, x) for x in re.findall(r"[a-z0-9]+|[\u0600-\u06ff\u200c]+", s)}
    return ((t - COLORS) or t) if drop_colors else t

def parts(q):
    return [x.strip() for x in q.split("|") if x.strip()] or [q]

def match(query, title, fa=False):
    best = (0, None)
    for q in parts(query):
        r = _match(q, title, fa)
        if r[1] and (not best[1] or r[0] > best[0]):
            best = r
        elif not best[1] and r[0] > best[0]:
            best = r
    return best

def _match(query, title, fa=False):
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

class NotFound(Exception):
    """Page loaded and parsed fine, but this marketplace does not list the product (not an extraction failure)."""
    def __init__(self, msg, kind="no_match"):
        super().__init__(msg); self.kind = kind

EN2FA = {v: k for k, v in FA2EN.items() if k not in ("ایفون", "هواوی", "ایر", "لپ‌تاپ", "اولترا")}
EN2FA["ultra"] = "اولترا"
EN2FA["lcd"] = "ال سی دی"
EN2FA["touch"] = "تاچ"
EN2FA["display"] = "نمایشگر"
NO_RESULTS = re.compile(r"(no results|0 results|did not match any|nothing found|no products found|نتیجه‌ای|نتیجه ای|یافت نشد|موردی یافت|محصولی یافت|没有找到|見つかりません|ничего не найдено)", re.I)

def ladder(query, m=None):
    """Search strings, most specific first. Persian-script markets also get a Persian-brand variant."""
    ps = parts(query)
    if len(ps) > 1:   # "English name | Persian name": search both, Persian first on Persian-script markets
        a, b = ladder(ps[0], m), ladder(ps[1], m)
        out = (b + a) if m and m.get("fa") else (a + b)
        return list(dict.fromkeys(out))
    query = ps[0]
    core = " ".join(w for w in query.split() if w.lower() not in COLORS) or query
    short = " ".join(w for w in core.split() if not re.fullmatch(r"\d+\s*(gb|tb)", w, re.I)) or core
    out = [core, short]
    if m and m.get("fa"):
        fa = " ".join(EN2FA.get(w.lower(), w) for w in short.split())
        out = [core, fa, short] if m.get("api") else [fa, short, core]
    seen = []
    for x in out:
        if x not in seen:
            seen.append(x)
    return seen

def url_for(m, q):
    return m["search"].format(q=quote(q), qp=quote_plus(q), qd=quote("-".join(q.split())))

def search_url(m, query):
    return url_for(m, ladder(query, m)[0])

def finish(m, raw, query, snap):
    offers = []
    for r in raw:
        score, mt = match(query, r["title"], m["fa"])
        if not mt:
            continue
        try:
            usd, toman = fx.convert(r["price"], r["currency"], snap)
        except ValueError:
            continue
        offers.append(dict(marketplace=m["name"], key=m["key"], region=m["region"], seller=r.get("seller") or (m["name"] + " (seller n/a)" if m["key"] == "torob" else m["name"]), title=r["title"],
                           url=r["url"], image=r.get("image", ""), price_orig=r["price"], currency=r["currency"], price_usd=round(usd, 4),
                           price=round(toman / 1e6, 4), match=mt[0], why=mt[1] + (" | " + r["note"] if r.get("note") else ""), src_ts=r.get("ts"), _s=score))
    if not offers:
        sample = "; ".join(x["title"][:40] for x in raw[:2])
        raise NotFound("page parsed (%d products, e.g. %s) but none matched '%s'" % (len(raw), sample, query))
    offers.sort(key=lambda o: (-o["_s"], o["price_usd"]))
    seen, uniq = set(), []
    for o in offers:
        k = (o["seller"], round(o["price_usd"], 2))
        if k not in seen:
            seen.add(k); uniq.append(o)
    for o in uniq:
        o.pop("_s")
    return uniq[:m.get("cap", PER_MARKET)]

def fix_units(offers, snap):
    """Iranian shops show Toman, some APIs Rial. If one Iranian market is ~10x off the others, correct it."""
    by = {}
    for o in offers:
        if o["region"] == "IR":
            by.setdefault(o["key"], []).append(o["price"])
    if len(by) < 3:
        return offers
    meds = {k: sorted(v)[len(v) // 2] for k, v in by.items()}
    ref = sorted(meds.values())[len(meds) // 2]
    for o in offers:
        if o["region"] != "IR" or not ref:
            continue
        ratio = meds[o["key"]] / ref
        f = .1 if 8 <= ratio <= 12.5 else 10 if .08 <= ratio <= .125 else None
        if f:
            o["price"] = round(o["price"] * f, 4); o["price_usd"] = round(o["price_usd"] * f, 4)
            o["price_orig"] = o["price_orig"] * f
            o["why"] += " (unit auto-corrected Rial/Toman)"
    return offers

def page_reason(m, status, html, have_products=False):
    t = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    title = re.sub(r"\s+", " ", t.group(1)).strip()[:70] if t else "-"
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "debug")
    try:
        os.makedirs(path, exist_ok=True)
        open(os.path.join(path, m["key"] + ".html"), "w", encoding="utf-8").write(html)
    except OSError:
        pass
    blocked = F.looks_blocked(status, html) or len(html) < 2500
    kind = "blocked by anti-bot/filter" if blocked else "no product/price found"
    return "%s (HTTP %s, title '%s', %d bytes, saved backend/debug/%s.html)" % (kind, status, title, len(html), m["key"])

DEBUG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "debug")
TOROB_EP = ["https://api.torob.com/v4/base-product/details/?source=next&prk={prk}",
            "https://api.torob.com/v4/base-product/sellers/?source=next&prk={prk}&sort=price&page=0&size=60"]

def _dump(name, text):
    """Raw responses are kept in backend/debug/ so a wrong/missing seller name can be diagnosed from the real data."""
    try:
        os.makedirs(DEBUG_DIR, exist_ok=True)
        open(os.path.join(DEBUG_DIR, name), "w", encoding="utf-8").write(text[:600000])
    except OSError:
        pass

def _align_units(items, ref):
    """Seller prices must be Toman like the search hit; if they are ~10x the hit price they are Rial."""
    ps = sorted(i["price"] for i in items)
    if not ps or not ref:
        return
    ratio = ps[0] / ref   # the search hit is the cheapest offer
    f = .1 if 7 <= ratio <= 13 else None
    for i in items:
        i["price"] = i["price"] * f if f else i["price"]
        i["currency"] = "IRT"

PAGE_HTML = {}   # prk -> (ts, html): Torob product pages read by the user's own browser (works when the server is blocked)
def _prk(u):
    return (re.search(r"/p/([0-9a-f-]{8,})", u or "") or [None, ""])[1]

def torob_sellers(raw, query):
    """Search hits are Torob 'base products' (shop_text is only '12 shops'). Real seller names + prices come from, in order:
    the details/sellers API (by random_key) -> JSON-LD on the product page -> JSON embedded in the page (__NEXT_DATA__)."""
    out = []
    hits = sorted(raw, key=lambda r: -match(query, r["title"], True)[0])[:3]
    for n, r in enumerate(hits):
        items, notes = [], []
        prk = r.get("prk") or (re.search(r"/p/([0-9a-f-]{8,})", r["url"]) or [None, ""])[1]
        for i, ep in enumerate(TOROB_EP if prk and not PAGE_HTML.get(prk) else []):
            try:
                st, txt = F.fetch(ep.format(prk=prk), "fast", TIMEOUT, True, direct=True)
                _dump("torob_%d_api%d.json" % (n, i), txt)
                items = from_json_sellers(json.loads(txt), r["url"], "IRT", r["title"])
                if items:
                    break
                notes.append("api%d: HTTP %s, no seller records" % (i, st))
            except Exception as e:
                notes.append("api%d: %s" % (i, str(e)[:80]))
        bp = PAGE_HTML.get(prk)
        if not items and bp and time.time() - bp[0] < 900:
            try:
                items = from_jsonld(BeautifulSoup(bp[1], "lxml"), r["url"], "IRR", first_only=True)
                if not any(i.get("seller") for i in items):
                    items = []
                    for blob in _json_blobs(BeautifulSoup(bp[1], "lxml")):
                        items += from_json_sellers(blob, r["url"], "IRT", r["title"])
            except Exception as e:
                notes.append("browser page: %s" % str(e)[:80])
        if not items:
            try:
                st, html = F.fetch(r["url"], "fast", TIMEOUT, False, direct=True)
                _dump("torob_%d_page.html" % n, html)
                soup = BeautifulSoup(html, "lxml")
                items = from_jsonld(soup, r["url"], "IRR", first_only=True)
                if not any(i.get("seller") for i in items):
                    items = []
                    for blob in _json_blobs(soup):
                        items += from_json_sellers(blob, r["url"], "IRT", r["title"])
                if not items:
                    notes.append("page: HTTP %s, %dB, no seller records" % (st, len(html)))
            except Exception as e:
                notes.append("page: %s" % str(e)[:80])
        items = [i for i in items if i.get("seller")]
        if items:
            _align_units(items, r["price"])
            for it in items:
                it["title"] = r["title"]
            out += items
        else:   # keep the hit itself, but say plainly that its seller list could not be read
            r = dict(r, seller=r.get("seller") or "", note="seller list not read (%s); %s" % (" | ".join(notes) or "no source", r.get("shops") or ""))
            out.append(r)
    return out

_API_MEMO = {}

def api_raw(m, query):
    k = (m["key"], query)
    hit = _API_MEMO.get(k)
    if hit and time.time() - hit[0] < 180:
        return hit[1]
    res = _api_raw(m, query)
    if res[0]:
        _API_MEMO[k] = (time.time(), res)
    return res

def _api_raw(m, query):
    tpls, handler = API_HANDLERS[m["api"]]
    last = None
    for q in ladder(query, m):
        for tpl in tpls:
            try:
                st, txt = F.fetch(tpl.format(q=quote(q)), "fast", TIMEOUT, True, direct=m["fa"])
                raw = [r for r in handler(txt, "") if match(query, r["title"], m["fa"])[1]]
                if raw and m["api"] == "torob":
                    raw = torob_sellers(raw, query)
                if raw:
                    return raw, None
                last = "API %s: HTTP %s, no matching products" % (tpl.split("/")[2], st)
            except Exception as e:
                last = "API %s: %s" % (tpl.split("/")[2], str(e)[:120])
    return [], last

def from_page(m, query, page, snap):
    """page = {url, status, html, trace} supplied by the browser."""
    html, st = page.get("html") or "", int(page.get("status") or 0)
    trace = page.get("trace") or ""
    if not html.strip():
        raise F.FetchError("browser could not load the page (%s)" % (trace or "no HTML received"))
    raw = extract_html(html, m, page.get("url") or url_for(m, query))
    if not raw:
        if NO_RESULTS.search(re.sub(r"<(script|style)[\s\S]*?</\1>", " ", html)) and len(html) > 2500 and not F.looks_blocked(st, html):
            raise NotFound("search page loaded but the marketplace reports no results for the query (%s)" % trace, "empty")
        raise RuntimeError("%s | browser: %s" % (page_reason(m, st, html), trace))
    return finish(m, raw, query, snap)

def scrape_market(m, query, snap):
    """Server-side only (CLI / fallback): fetch with Scrapling and extract."""
    raw, last = [], None
    if m.get("api"):
        raw, last = api_raw(m, query)
    if not raw:
        reasons = []
        for mode in (m["mode"], "stealth" if m["mode"] == "fast" else "fast"):
            for q in ladder(query, m):
                try:
                    st, html = F.fetch(url_for(m, q), mode, TIMEOUT)
                except F.FetchError as e:
                    reasons.append("%s: %s" % (mode, e))
                    if F.is_network_error(e):
                        raise F.FetchError(" || ".join(reasons) + " | check VPN/proxy (Settings > Proxy)")
                    break
                raw = extract_html(html, m, url_for(m, q))
                if raw:
                    break
                reasons.append("%s: %s" % (mode, page_reason(m, st, html)))
            if raw:
                break
        if not raw:
            raise RuntimeError(" || ".join(reasons) + (" | " + last if last else ""))
    return finish(m, raw, query, snap)

def classify(msg):
    """unreachable = filtered/not loadable (turn on proxy); blocked = anti-bot/geo block; parse = layout unknown."""
    m = (msg or "").lower()
    if "could not load" in m or "no page received" in m or F.is_network_error(msg) or "fetch failed" in m or "err_" in m or "stalled" in m or "fetch timeout" in m:
        return "unreachable"
    if "blocked by" in m or "403" in m or "access denied" in m or "request rejected" in m:
        return "blocked"
    return "parse"

def run_markets(ms, query, worker):
    offers, failed, notfound, done = [], [], [], set()
    ex = ThreadPoolExecutor(max_workers=WORKERS)
    def job(m):
        try:
            return m, worker(m), None
        except NotFound as e:
            return m, None, e
        except Exception as e:
            return m, None, str(e) or type(e).__name__
    futs = [ex.submit(job, m) for m in ms]
    try:
        for f in as_completed(futs, timeout=TOTAL_TIMEOUT):
            m, res, err = f.result()
            done.add(m["key"])
            if res:
                offers += res
            elif isinstance(err, NotFound):
                notfound.append(dict(market=m["name"], key=m["key"], reason=str(err), kind=err.kind, url=search_url(m, query)))
            else:
                failed.append(dict(market=m["name"], key=m["key"], reason=err, kind=classify(err), url=search_url(m, query)))
    except Exception:
        pass
    for m in ms:
        if m["key"] not in done:
            failed.append(dict(market=m["name"], key=m["key"], reason="timeout (total limit %ss)" % TOTAL_TIMEOUT, kind="timeout", url=search_url(m, query)))
    ex.shutdown(wait=False, cancel_futures=True)
    order = {m["key"]: i for i, m in enumerate(MARKETS)}
    for l in (failed, notfound):
        l.sort(key=lambda x: order[x["key"]])
    offers.sort(key=lambda o: (order[o["key"]], o["price_usd"]))
    return offers, failed, notfound

def scrape_all(query, keys=None, snap=None):
    ms = [BY_KEY[k] for k in keys] if keys else MARKETS
    snap = snap or fx.snapshot()
    o, f, n = run_markets(ms, query, lambda m: scrape_market(m, query, snap))
    return fix_units(o, snap), f, n

def ingest(query, pages, keys=None, snap=None):
    """pages: list of {key,url,status,html,trace} from the browser (several per market = several search URLs).
    API markets (Torob/Digikala) use their JSON API first."""
    ms = [BY_KEY[k] for k in keys] if keys else MARKETS
    snap = snap or fx.snapshot()
    by = {}
    for p in pages:
        if p.get("key") == "torobp":
            if p.get("html") and _prk(p.get("url")):
                PAGE_HTML[_prk(p["url"])] = (time.time(), p["html"])
                _API_MEMO.clear()
            continue
        by.setdefault(p.get("key"), []).append(p)
    def worker(m):
        err = None
        if m.get("api"):
            raw, err = api_raw(m, query)
            if raw:
                return finish(m, raw, query, snap)
        pgs = by.get(m["key"])
        if not pgs:
            raise F.FetchError("no page received from the browser" + (" | " + err if err else ""))
        last, nf = None, None
        for pg in pgs:
            try:
                return from_page(m, query, pg, snap)
            except NotFound as e:
                nf = e
            except Exception as e:
                last = e
        if last is None and nf is not None:
            raise nf
        raise type(last)(str(last) + (" | " + err if err else ""))
    o, f, n = run_markets(ms, query, worker)
    return fix_units(o, snap), f, n
