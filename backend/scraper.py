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

def tokens(s):
    return set(re.findall(r"[a-z0-9]+|[\u0600-\u06ff]+", s.lower()))

def match(query, title, fa=False):
    q, t = tokens(query), tokens(title)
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

def scrape_market(m, query):
    """Return list of offers for one market, or raise F.FetchError/RuntimeError with the reason."""
    url, raw, last = search_url(m, query), [], None
    if m.get("api"):
        tpl, handler = API_HANDLERS[m["api"]]
        try:
            st, txt = F.fetch(tpl.format(q=quote(query)), "fast", TIMEOUT)
            raw = handler(txt, url)
        except Exception as e:
            last = "API: %s" % e
    if not raw:
        try:
            st, html = F.fetch(url, m["mode"], TIMEOUT)
        except F.FetchError as e:
            raise F.FetchError("%s%s" % (e, " | " + last if last else ""))
        raw = extract_html(html, m, url)
        if not raw:
            why = "blocked by anti-bot (HTTP %s)" % st if F.looks_blocked(st, html) else "no product/price found in page (HTTP %s; selectors may need updating)" % st
            raise RuntimeError(why + (" | " + last if last else ""))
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
        except F.FetchError:
            try:
                return m, scrape_market(m, query), None   # one retry on network errors only
            except Exception as e2:
                return m, None, str(e2) or type(e2).__name__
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
