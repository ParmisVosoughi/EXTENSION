"""HTML/JSON -> raw offers. Strategy order: JSON-LD, per-market CSS selectors, generic heuristic."""
import json, re
from urllib.parse import urljoin
from bs4 import BeautifulSoup

_DIG = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
CUR = r"(?:US\s?\$|MX\$|R\$|S\$|[$€£¥₹₩₽₫฿]|USD|EUR|GBP|CNY|RMB|JPY|RUB|INR|KRW|SGD|MXN|ARS|BRL|THB|MYR|IDR|PHP|VND|Rs\.?|RM|تومان|ریال|руб\.?|₽|円|원|元)"
NUM = r"\d{1,3}(?:[ \u00a0,.٬]\d{3})+(?:[.,٫]\d{1,2})?|\d+(?:[.,٫]\d{1,2})?"
PRICE_RE = re.compile(rf"{CUR}\s*({NUM})|({NUM})\s*{CUR}", re.I)
NUM_RE = re.compile(NUM)

def to_number(s):
    s = s.translate(_DIG).replace("٬", ",").replace("٫", ".").replace("\u00a0", " ").strip().replace(" ", "")
    c, d = "," in s, "." in s
    if c and d:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        s = s.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif c or d:
        sep = "," if c else "."
        p = s.split(sep)
        s = s.replace(sep, "") if (len(p) > 2 or len(p[1]) == 3) else s.replace(sep, ".")
    try:
        v = float(s)
        return v if v > 0 else None
    except ValueError:
        return None

def detect_currency(text, default):
    t = text
    for k, c in (("ریال", "IRR"), ("تومان", "IRT"), ("₹", "INR"), ("Rs", "INR"), ("₽", "RUB"), ("руб", "RUB"), ("円", "JPY"),
                 ("₩", "KRW"), ("원", "KRW"), ("R$", "BRL"), ("S$", "SGD"), ("MX$", "MXN"), ("RM", "MYR"), ("฿", "THB"),
                 ("₫", "VND"), ("€", "EUR"), ("£", "GBP"), ("元", "CNY"), ("RMB", "CNY")):
        if k in t:
            return c
    if "¥" in t:
        return default if default in ("CNY", "JPY") else "CNY"
    if "$" in t:
        return default if default in ("USD", "SGD", "MXN", "ARS") else "USD"
    return default

def price_from_text(text, default, bare=False):
    if not text:
        return None, default
    text = text.translate(_DIG)
    m = PRICE_RE.search(text)
    if m:
        v = to_number(m.group(1) or m.group(2))
        return (v, detect_currency(text, default)) if v else (None, default)
    if bare:
        m = NUM_RE.search(text)
        if m:
            v = to_number(m.group(0))
            return (v, detect_currency(text, default)) if v else (None, default)
    return None, default

def _txt(el):
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)) if el else ""

def _img(el, base):
    if not el:
        return ""
    i = el if el.name == "img" else el.find("img")
    if not i:
        return ""
    for a in ("src", "data-src", "data-lazy-src", "data-original"):
        v = i.get(a)
        if v and not v.startswith("data:"):
            return urljoin(base, v)
    return ""

def _walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)

def _offer_price(of):
    ps = of.get("priceSpecification")
    raw = of.get("price") or of.get("lowPrice") or (ps.get("price") if isinstance(ps, dict) else None)
    return to_number(str(raw)) if raw not in (None, "") else None

def from_jsonld(soup, base, cur, first_only=False):
    """schema.org Product(s); every offer inside (AggregateOffer.offers / offers list) becomes one item with its seller."""
    out, groups = [], []
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(s.string or s.get_text() or "")
        except Exception:
            continue
        for o in _walk(data):
            t = o.get("@type")
            t = " ".join(t) if isinstance(t, list) else str(t or "")
            name = o.get("name")
            if "Product" not in t or not isinstance(name, str):
                continue
            offers = o.get("offers")
            offers = offers if isinstance(offers, list) else [offers] if isinstance(offers, dict) else []
            flat = []
            for of in offers:
                if isinstance(of, dict):
                    sub = of.get("offers")
                    flat += [x for x in sub if isinstance(x, dict)] if isinstance(sub, list) and sub else [of]
            if not flat:
                continue
            grp = len(out)
            img = o.get("image")
            img = img[0] if isinstance(img, list) and img else img
            img = img.get("url") if isinstance(img, dict) else img
            for of in flat:
                v = _offer_price(of)
                if not v:
                    continue
                sl = of.get("seller")
                seller = (sl.get("name") if isinstance(sl, dict) else sl) or ""
                if not seller and isinstance(of.get("name"), str) and of["name"].strip() != name.strip():
                    seller = of["name"].strip()   # Torob: Offer.name is the shop name
                out.append(dict(title=name.strip(), price=v, currency=of.get("priceCurrency") or cur,
                                url=urljoin(base, of.get("url") or o.get("url") or base),
                                image=urljoin(base, img) if isinstance(img, str) else "", seller=seller if isinstance(seller, str) else "", _g=grp))
            groups.append(grp)
    if first_only and out:   # product page: the main product is the one with the most offers (others are "related items")
        from collections import Counter
        g = Counter(i["_g"] for i in out).most_common(1)[0][0]
        out = [i for i in out if i["_g"] == g]
    for i in out:
        i.pop("_g", None)
    return out

def from_selectors(soup, sel, base, cur):
    out = []
    if not sel:
        return out
    for card in soup.select(sel["card"]):
        t = card.select_one(sel["title"])
        title = (t.get("title") or t.get("aria-label") or _txt(t)) if t else ""
        pe = card.select_one(sel["price"])
        v, c = price_from_text(_txt(pe), cur, bare=True) if pe else (None, cur)
        a = card.select_one(sel["link"]) or card.find("a", href=True)
        if a is not None and not a.get("href"):
            a = card.find("a", href=True)
        if not title or not v or not a:
            continue
        s = card.select_one(sel["seller"]) if sel.get("seller") else None
        out.append(dict(title=title.strip(), price=v, currency=c, url=urljoin(base, a["href"]),
                        image=_img(card.select_one(sel["image"]) if sel.get("image") else card, base), seller=_txt(s)))
    return out

BARE_FA = re.compile(r"(?<![\d.,])(\d{1,3}(?:[,\u066c]\d{3})+)(?!\d)")

def _bare_price(txt, cur):
    m = BARE_FA.search(txt.translate(_DIG))
    v = to_number(m.group(1)) if m else None
    return (v, cur) if v and v >= 100000 else (None, cur)

def _title_for(a):
    """Product title for a card link: title attr, inner heading / title-ish element, image alt, then the link text."""
    c = [a.get("title")]
    for sel in ("h1,h2,h3,h4", "[class*=title],[class*=name]"):
        el = a.select_one(sel)
        c.append(_txt(el) if el else "")
    img = a.find("img")
    c += [img.get("alt") if img else "", _txt(a)]
    for x in c:
        x = (x or "").strip()
        if 12 <= len(x) <= 300:
            return x
    return ""

def from_heuristic(soup, base, cur, fa=False):
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith(("#", "javascript:")):
            continue
        title = _title_for(a)
        inside = bool(PRICE_RE.search(title))      # price sits inside the link text itself
        if inside:
            title = re.sub(r"\s+", " ", PRICE_RE.sub(" ", title)).strip()
        if len(title) < 12:
            continue
        node = a
        for _ in range(5):
            txt = _txt(node)
            ptxt = txt if inside else txt.replace(title, " ")
            v, c = price_from_text(ptxt, cur)
            if not v and fa:
                v, c = _bare_price(ptxt, cur)
            if v:
                url = urljoin(base, href)
                if url not in seen:
                    seen.add(url)
                    out.append(dict(title=title.strip(), price=v, currency=c, url=url, image=_img(node, base), seller=""))
                break
            if node.parent is None or node.parent.name in ("body", "html", "[document]"):
                break
            node = node.parent
    return out

TITLE_KEYS = ("title_fa", "title", "name", "name1", "productName", "product_name", "title_en", "name_fa", "fullName")
PRICE_KEYS = ("selling_price", "sellingPrice", "final_price", "finalPrice", "sale_price", "salePrice", "current_price", "currentPrice",
              "min_price", "minPrice", "price", "lowPrice")
URL_KEYS = ("web_client_absolute_url", "productUrl", "product_url", "url", "uri", "link", "href", "slug")

_PK = re.compile(r"price", re.I)
_PX = re.compile(r"(old|orig|discount|before|compare|rrp|max|percent|unit|ship|tax|diff|rate|count|text|label|format|currency|title)", re.I)
_TK = re.compile(r"(title|name)", re.I)
_TX = re.compile(r"(brand|categor|seller|shop|store|file|class|user|author|key|slug|icon|image|alt)", re.I)

def _num(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v) if v > 0 else None
    return to_number(v) if isinstance(v, str) and len(v) < 25 else None

def _find_price(d, depth=0):
    for k in PRICE_KEYS:
        n = _num(d.get(k))
        if n:
            return n
    for k, v in d.items():
        if _PK.search(k) and not _PX.search(k):
            n = _num(v)
            if n:
                return n
    if depth < 3:
        for v in d.values():
            if isinstance(v, dict):
                p = _find_price(v, depth + 1)
                if p:
                    return p
    return None

def _find_title(o):
    for k in TITLE_KEYS:
        if isinstance(o.get(k), str) and len(o[k]) >= 8:
            return o[k]
    for k, v in o.items():
        if _TK.search(k) and not _TX.search(k) and isinstance(v, str) and 8 <= len(v) <= 250 and not v.startswith("http"):
            return v
    return None

def _find_url(d):
    for k in URL_KEYS:
        v = d.get(k)
        if isinstance(v, dict):
            v = v.get("uri") or v.get("url")
        if isinstance(v, str) and v and len(v) < 500:
            return v
    return ""

def _json_blobs(soup):
    for s in soup.find_all("script"):
        t = (s.string or s.get_text() or "").strip()
        if not t or len(t) > 8_000_000:
            continue
        cands = [t] if (s.get("type") == "application/json" or s.get("id") == "__NEXT_DATA__") else []
        if not cands:
            i, j = t.find("{"), t.rfind("}")
            if 0 <= i < j and "ld+json" not in (s.get("type") or ""):
                cands = [t[i:j + 1]]
        for c in cands:
            try:
                yield json.loads(c)
            except Exception:
                pass

def from_embedded(soup, base, cur):
    """Product-like dicts (title + price) inside SPA state blobs (__NEXT_DATA__, window.__STATE__ ...)."""
    out, seen = [], set()
    for blob in _json_blobs(soup):
        for o in _walk(blob):
            title = _find_title(o)
            if not title:
                continue
            price = _find_price(o)
            if not price:
                continue
            key = (title, price)
            if key in seen:
                continue
            seen.add(key)
            img = o.get("image") or o.get("image_url") or o.get("imageUrl") or _dig(o, "images", "main", "url")
            img = img[0] if isinstance(img, list) and img else img
            u = _find_url(o)
            out.append(dict(title=title.strip(), price=price, currency=cur, url=urljoin(base, u) if u else base,
                            image=urljoin(base, img) if isinstance(img, str) else "", seller=""))
            if len(out) >= 200:
                return out
    return out

def extract_html(html, market, base):
    soup = BeautifulSoup(html, "lxml")
    cur = market["currency"]
    for fn in (lambda: from_jsonld(soup, base, cur), lambda: from_selectors(soup, market.get("sel"), base, cur), lambda: from_embedded(soup, base, cur),
               lambda: from_heuristic(soup, base, cur, market.get("fa"))):
        try:
            r = fn()
        except Exception:
            r = []
        if r:
            return r
    return []

def _dig(o, *path):
    for p in path:
        o = o.get(p) if isinstance(o, dict) else None
    return o

def _json(text):
    try:
        return json.loads(text)
    except ValueError:
        i, j = text.find("{"), text.rfind("}")
        return json.loads(text[i:j + 1])

def _ts(v):
    """epoch s/ms or ISO string -> epoch seconds (None if unknown)."""
    import datetime
    try:
        if isinstance(v, (int, float)) or (isinstance(v, str) and v.replace(".", "", 1).isdigit()):
            v = float(v); v = v / 1000 if v > 1e11 else v
            return v if v > 1e9 else None
        if isinstance(v, str) and v[:2] == "20":
            return datetime.datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
    except (ValueError, OverflowError):
        pass
    return None

def _first_ts(d, keys=("last_price_change_date", "updated_at", "last_update", "update_time", "date", "created_at")):
    for k in keys:
        t = _ts(d.get(k))
        if t:
            return t

def from_digikala(text, base):
    out = []
    for p in (_dig(_json(text), "data", "products") or []):
        price = _dig(p, "default_variant", "price", "selling_price")
        title = p.get("title_fa") or p.get("title_en")
        uri = _dig(p, "url", "uri") or "/product/dkp-%s/" % p.get("id")
        if title and price:
            imgs = _dig(p, "images", "main", "url") or [""]
            out.append(dict(title=title, price=float(price), currency="IRR", url=urljoin("https://www.digikala.com", uri),
                            image=imgs[0], seller=_dig(p, "default_variant", "seller", "title") or "Digikala", ts=_first_ts(p)))
    return out

_COUNT = re.compile(r"^\s*(?:در|از|in|from)?\s*\d+\s*(?:\+)?\s*(?:فروشگاه|فروشنده|shops?|stores?|sellers?)", re.I)
SELLER_KEYS = ("shop_name", "shopName", "shop_title", "seller_name", "sellerName", "seller_title", "store_name", "storeName", "merchant_name", "merchant",
               "shop", "seller", "store")
OFFER_URL_KEYS = ("page_url", "product_url", "shop_url", "buy_url", "web_client_absolute_url", "url", "link", "more_info_url")

def _name_of(v):
    if isinstance(v, dict):
        v = v.get("name") or v.get("title") or v.get("shop_name") or v.get("shop_text")
    if isinstance(v, str):
        v = re.sub(r"\s+", " ", v).strip()
        if 1 < len(v) <= 80 and not v.startswith("http") and not _COUNT.match(v.translate(_DIG)):
            return v
    return ""

def seller_name(d):
    """Shop name of one Torob-style record. 'shop_text' is only used when it is a real name, not '12 shops'."""
    for k in SELLER_KEYS:
        n = _name_of(d.get(k))
        if n:
            return n
    return _name_of(d.get("shop_text"))

def from_json_sellers(data, base, cur, title=""):
    """Walk any JSON (Torob details/sellers API, __NEXT_DATA__ ...) and return one item per {seller name + price} record."""
    out, seen = [], set()
    for o in _walk(data):
        name = seller_name(o)
        if not name:
            continue
        price = None
        for k in ("price", "selling_price", "final_price", "min_price", "priceToman", "price_toman"):
            price = _num(o.get(k))
            if price:
                break
        if not price:
            continue
        key = (name, price)
        if key in seen:
            continue
        seen.add(key)
        u = ""
        for k in OFFER_URL_KEYS:
            if isinstance(o.get(k), str) and o[k]:
                u = o[k]
                break
        out.append(dict(title=(o.get("name1") or o.get("name2") or o.get("title") or title or "").strip(), price=price, currency=cur,
                        url=urljoin(base, u) if u else base, image=o.get("image_url") or "", seller=name, ts=_first_ts(o)))
    return out

def from_torob(text, base):
    out = []
    for r in (_json(text).get("results") or []):
        price, title = r.get("price"), r.get("name1") or r.get("name2")
        if not title or not price:
            continue
        url = r.get("web_client_absolute_url") or ("https://torob.com/p/%s/" % r.get("random_key"))
        if url.startswith("/"):
            url = "https://torob.com" + url
        out.append(dict(title=title, price=float(price), currency="IRT", url=url, image=r.get("image_url") or "",
                        seller=seller_name(r), prk=r.get("random_key") or "", shops=r.get("shop_text") or "", ts=_first_ts(r)))
    return out

API_HANDLERS = {   # (list of endpoint templates tried in order, parser)
    "digikala": (["https://api.digikala.com/v1/search/?q={q}", "https://api.digikala.com/v1/search/?q={q}&page=1", "https://api.digikala.com/v2/search/?q={q}",
                  "https://api.digikala.com/v1/categories/search/?q={q}",
                  "https://api.digikala.com/v1/categories/mobile-phone/search/?q={q}"], from_digikala),
    "torob": (["https://api.torob.com/v4/base-product/search/?query={q}&page=0"], from_torob),
}
