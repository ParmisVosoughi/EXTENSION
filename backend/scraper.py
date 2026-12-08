"""Scrape all markets in parallel, match titles to the query, normalise prices."""
import json, os, re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import quote, quote_plus
import fetcher as F
from extract import API_HANDLERS, extract_html
from markets import MARKETS, BY_KEY

USD_TOMAN = float(os.environ.get("PM_USD_TOMAN", 60850))
# units of USD per 1 unit of currency (approximate static defaults; override via PM_FX_JSON='{"CNY":0.139}')
RATES = {"USD": 1, "EUR": 1.08, "GBP": 1.27, "CNY": .138, "JPY": .0067, "INR": .0119, "KRW": .00072, "RUB": .011, "SGD": .74,
         "MXN": .055, "ARS": .001, "BRL": .18, "THB": .029, "MYR": .22, "IDR": .000063, "PHP": .0175, "VND": .00004,
         "IRT": 1 / USD_TOMAN, "IRR": 1 / (USD_TOMAN * 10)}
RATES.update(json.loads(os.environ.get("PM_FX_JSON", "{}")))
PER_MARKET = int(os.environ.get("PM_PER_MARKET", 5))
TIMEOUT = int(os.environ.get("PM_FETCH_TIMEOUT", 25))
TOTAL_TIMEOUT = int(os.environ.get("PM_TOTAL_TIMEOUT", 240))
WORKERS = int(os.environ.get("PM_WORKERS", 8))

COLORS = {"black", "white", "silver", "gray", "grey", "blue", "green", "red", "gold", "pink", "purple", "titanium", "violet",
          "yellow", "orange", "navy", "cream", "beige", "midnight", "starlight", "graphite", "phantom", "lavender", "mint"}
def tokens(s, drop_colors=False):
    s = re.sub(r"(\d+)\s*(gb|tb|mb|mah|hz|inch|mm|w)\b", r"\1\2", s.lower())
    t = set(re.findall(r"[a-z0-9]+|[\u0600-\u06ff]+", s))
    return (t - COLORS) or t if drop_colors else t

def match(query, title, fa=False):
    q, t = tokens(query, True), tokens(title)
    if not q:
        return 0, "unverified"
    score = len(q & t) / len(q)
    nums = {x for x in q if re.search(r"\d", x)}
    num_ok = nums <= t if nums else True
    if score < (0.4 if fa else 0.5) or not num_ok:
        return score, None
    lab = "confirmed" if score >= .8 else "probable" if score >= .6 else "unverified"
    why = {"confirmed": "All query tokens incl. model/capacity found in title",
           "probable": "Most query tokens found in title", "unverified": "Partial title match only"}[lab]
    return score, (lab, why)

def to_usd(v, cur):
    r = RATES.get(cur)
    if r is None:
        raise ValueError("no FX rate for currency %s" % cur)
    return v * r

def search_url(m, query):
    return m["search"].format(q=quote(query), qp=quote_plus(query), qd=quote("-".join(query.split())))

def _why(m, st, html):
    t = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    title = re.sub(r"\s+", " ", t.group(1)).strip()[:70] if t else "-"
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "debug")
    try:
        os.makedirs(path, exist_ok=True)
        open(os.path.join(path, m["key"] + ".html"), "w", encoding="utf-8").write(html)
    except OSError:
        pass
    kind = "blocked by anti-bot" if F.looks_blocked(st, html) else "no product/price found"
    return "%s (HTTP %s, title '%s', %d bytes, saved backend/debug/%s.html)" % (kind, st, title, len(html), m["key"])

def scrape_market(m, query):
    """Return list of offers for one market, or raise F.FetchError/RuntimeError with the reason."""
    url, raw, last = search_url(m, query), [], None
    if m.get("api"):
        tpls, handler = API_HANDLERS[m["api"]]
        for tpl in tpls:
            try:
                st, txt = F.fetch(tpl.format(q=quote(query)), "fast", TIMEOUT, True)
                raw = handler(txt, url)
                if raw:
                    break
                last = "API %s: HTTP %s, no products" % (tpl.split("/")[2], st)
            except Exception as e:
                last = "API %s: %s" % (tpl.split("/")[2], str(e)[:120])
    if not raw:
        reasons = []
        for mode in ([m["mode"], "stealth" if m["mode"] == "fast" else "fast"]):
            try:
                st, html = F.fetch(url, mode, TIMEOUT)
            except F.FetchError as e:
                reasons.append("%s: %s" % (mode, e))
                if "Timeout" in str(e) or "DNSError" in str(e):
                    break          # host unreachable from this network; a browser will not help
                continue
            raw = extract_html(html, m, url)
            if raw:
                break
            reasons.append("%s: %s" % (mode, _why(m, st, html)))
        if not raw:
            net = all(("Timeout" in r or "DNSError" in r or "ConnectionError" in r) for r in reasons)
            raise (F.FetchError if net else RuntimeError)(" || ".join(reasons) + (" | " + last if last else ""))
    offers = []
    for r in raw:
        score, mt = match(query, r["title"], m["fa"])
        if not mt:
            continue
        try:
            usd = to_usd(r["price"], r["currency"])
        except ValueError:
            continue
        offers.append(dict(marketplace=m["name"], key=m["key"], seller=r.get("seller") or m["name"], title=r["title"],
                           url=r["url"], image=r.get("image", ""), price_orig=r["price"], currency=r["currency"],
                           price_usd=round(usd, 4), price=round(usd * USD_TOMAN / 1e6, 3), match=mt[0], why=mt[1], _s=score))
    if not offers:
        raise RuntimeError("page parsed (%d items) but none matched the query '%s'" % (len(raw), query))
    offers.sort(key=lambda o: -o["_s"])
    for o in offers:
        o.pop("_s")
    return offers[:PER_MARKET]

def scrape_all(query, keys=None):
    ms = [BY_KEY[k] for k in keys] if keys else MARKETS
    offers, failed = [], []
    def job(m):
        try:
            return m, scrape_market(m, query), None
        except Exception as e:
            return m, None, str(e) or type(e).__name__
    ex = ThreadPoolExecutor(max_workers=WORKERS)
    futs = {ex.submit(job, m): m for m in ms}
    done = set()
    try:
        for f in as_completed(futs, timeout=TOTAL_TIMEOUT):
            m, res, err = f.result(); done.add(m["key"])
            if res:
                offers += res
            else:
                failed.append(dict(market=m["name"], key=m["key"], reason=err, url=search_url(m, query)))
    except Exception:
        pass
    for m in ms:
        if m["key"] not in done:
            failed.append(dict(market=m["name"], key=m["key"], reason="timeout (total scrape limit %ss)" % TOTAL_TIMEOUT, url=search_url(m, query)))
    ex.shutdown(wait=False, cancel_futures=True)
    order = {m["key"]: i for i, m in enumerate(MARKETS)}
    failed.sort(key=lambda x: order[x["key"]]); offers.sort(key=lambda o: (order[o["key"]], o["price_usd"]))
    return offers, failed
