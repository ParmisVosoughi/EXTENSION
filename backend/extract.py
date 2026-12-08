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

def from_jsonld(soup, base, cur):
    out = []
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
            offers = offers[0] if isinstance(offers, list) and offers else offers
            if not isinstance(offers, dict):
                continue
            ps = offers.get("priceSpecification")
            raw = offers.get("price") or offers.get("lowPrice") or (ps.get("price") if isinstance(ps, dict) else None)
            v = to_number(str(raw)) if raw not in (None, "") else None
            if not v:
                continue
            img = o.get("image")
            img = img[0] if isinstance(img, list) and img else img
            img = img.get("url") if isinstance(img, dict) else img
            seller = (offers.get("seller") or {}).get("name") if isinstance(offers.get("seller"), dict) else ""
            out.append(dict(title=name.strip(), price=v, currency=offers.get("priceCurrency") or cur,
                            url=urljoin(base, o.get("url") or offers.get("url") or base), image=urljoin(base, img) if isinstance(img, str) else "",
                            seller=seller or ""))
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

def from_heuristic(soup, base, cur):
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith(("#", "javascript:")):
            continue
        title = a.get("title") or _txt(a)
        img = a.find("img")
        if len(title) < 12 and img is not None:
            title = img.get("alt") or title
        if len(title) < 12 or len(title) > 300:
            continue
        node = a
        for _ in range(5):
            txt = _txt(node)
            v, c = price_from_text(txt.replace(title, " "), cur)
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

def extract_html(html, market, base):
    soup = BeautifulSoup(html, "lxml")
    cur = market["currency"]
    for fn in (lambda: from_jsonld(soup, base, cur), lambda: from_selectors(soup, market.get("sel"), base, cur),
               lambda: from_heuristic(soup, base, cur)):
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

def from_digikala(text, base):
    out = []
    for p in (_dig(json.loads(text), "data", "products") or []):
        price = _dig(p, "default_variant", "price", "selling_price")
        title = p.get("title_fa") or p.get("title_en")
        uri = _dig(p, "url", "uri") or "/product/dkp-%s/" % p.get("id")
        if title and price:
            imgs = _dig(p, "images", "main", "url") or [""]
            out.append(dict(title=title, price=float(price), currency="IRR", url=urljoin("https://www.digikala.com", uri),
                            image=imgs[0], seller="Digikala"))
    return out

def from_torob(text, base):
    out = []
    for r in (json.loads(text).get("results") or []):
        price, title = r.get("price"), r.get("name1") or r.get("name2")
        if not title or not price:
            continue
        url = r.get("web_client_absolute_url") or ("https://torob.com/p/%s/" % r.get("random_key"))
        out.append(dict(title=title, price=float(price), currency="IRT", url=url, image=r.get("image_url") or "",
                        seller=r.get("shop_text") or "Torob"))
    return out

API_HANDLERS = {
    "digikala": ("https://api.digikala.com/v1/search/?q={q}", from_digikala),
    "torob": ("https://api.torob.com/v4/base-product/search/?query={q}&page=0", from_torob),
}
