import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["PM_DB"] = os.path.join(tempfile.mkdtemp(), "t.db")
import fetcher, extract, scraper, app as appmod
from markets import MARKETS, BY_KEY

Q = "Samsung Galaxy S25 Ultra 256GB"
LD = '<script type="application/ld+json">%s</script>' % json.dumps({"@type": "ItemList", "itemListElement": [
    {"@type": "ListItem", "item": {"@type": "Product", "name": "Samsung Galaxy S25 Ultra 256GB Black", "url": "/p/1",
     "offers": {"@type": "Offer", "price": "1,199.99", "priceCurrency": "USD"}}},
    {"@type": "ListItem", "item": {"@type": "Product", "name": "Phone Case for Galaxy", "url": "/p/2", "offers": {"price": "9.99", "priceCurrency": "USD"}}}]})
SEL = '<ul><li class="product"><a class="woocommerce-LoopProduct-link" href="/x/1"><h2 class="woocommerce-loop-product__title">Samsung Galaxy S25 Ultra 256GB</h2><span class="price"><span class="amount">۷۵,۰۰۰,۰۰۰ تومان</span></span></a></li></ul>'
HEUR = '<div><div class="c"><a href="/item/9">Samsung Galaxy S25 Ultra 256GB Titanium</a><span>US $1,150.00</span></div></div>'
DK = json.dumps({"data": {"products": [{"id": 5, "title_fa": "گوشی سامسونگ Galaxy S25 Ultra 256GB", "url": {"uri": "/product/dkp-5/x/"},
     "default_variant": {"price": {"selling_price": 750000000}}, "images": {"main": {"url": ["http://i/1.jpg"]}}}]}})
TB = json.dumps({"results": [{"name1": "Samsung Galaxy S25 Ultra 256GB", "price": 74000000, "shop_text": "ShopX", "random_key": "abc"}]})

class T(unittest.TestCase):
    def test_price_parsing(self):
        self.assertEqual(extract.to_number("1,199.99"), 1199.99)
        self.assertEqual(extract.to_number("1.234,56"), 1234.56)
        self.assertEqual(extract.to_number("75,000,000"), 75000000)
        self.assertEqual(extract.to_number("۷۵٬۰۰۰"), 75000)
        self.assertEqual(extract.price_from_text("US $1,150.00", "USD"), (1150.0, "USD"))
        self.assertEqual(extract.price_from_text("12 990 ₽", "RUB"), (12990.0, "RUB"))
        self.assertEqual(extract.price_from_text("۷۵,۰۰۰,۰۰۰ تومان", "IRT"), (75000000.0, "IRT"))
        self.assertEqual(extract.price_from_text("¥ 8,999", "CNY"), (8999.0, "CNY"))
    def test_strategies(self):
        m = BY_KEY["amazon"]
        self.assertEqual(len(extract.extract_html(LD, m, "https://x.com/s")), 2)
        r = extract.extract_html(SEL, BY_KEY["parstel"], "https://parstellshop.com/")
        self.assertEqual((r[0]["price"], r[0]["currency"]), (75000000.0, "IRT"))
        r = extract.extract_html(HEUR, BY_KEY["pcpartpicker"], "https://pcpartpicker.com/")
        self.assertEqual((r[0]["price"], r[0]["url"]), (1150.0, "https://pcpartpicker.com/item/9"))
        self.assertEqual(extract.extract_html("<html><body>nothing</body></html>", m, "https://x"), [])
    def test_embedded_json_and_tokens(self):
        nd = '<script id="__NEXT_DATA__" type="application/json">%s</script>' % json.dumps({"props": {"x": [
            {"title_fa": "گوشی سامسونگ Galaxy S25 Ultra 256 GB", "url": {"uri": "/product/dkp-1/"}, "default_variant": {"price": {"selling_price": 700000000}}}]}})
        r = extract.extract_html(nd, BY_KEY["technolife"], "https://www.technolife.com/")
        self.assertEqual((r[0]["price"], r[0]["currency"]), (700000000.0, "IRT"))
        self.assertEqual(scraper.match("Samsung Galaxy S25 Ultra 256GB Titanium Black", "Samsung Galaxy S25 Ultra 5G (Titanium Silverblue, 256 GB)")[1][0], "confirmed")
        self.assertEqual(extract.from_torob("<html><body>" + TB + "</body></html>", "")[0]["price"], 74000000.0)
    def test_match(self):
        self.assertEqual(scraper.match(Q, "Samsung Galaxy S25 Ultra 256GB Black")[1][0], "confirmed")
        self.assertIsNone(scraper.match(Q, "Samsung Galaxy S24 Ultra 512GB")[1])
        self.assertIsNone(scraper.match(Q, "Phone Case for Galaxy")[1])

def fake_factory(fail):
    def fake(url, mode="fast", timeout=25, raw=False):
        host = url.split("/")[2]
        if "api.digikala.com" in url: return 200, DK
        if "api.torob.com" in url: return 200, TB
        for k, why in fail.items():
            if BY_KEY[k]["search"].split("/")[2] == host:
                if why == "net": raise fetcher.FetchError("ConnectionError: boom")
                if why == "captcha": return 403, "<html>Robot Check captcha</html>"
                if why == "empty": return 200, "<html><body><p>No results</p></body></html>"
        if host in ("asangsm.com", "parstellshop.com", "plazadigital.ir"): return 200, SEL
        if host in ("www.amazon.com", "pcpartpicker.com"): return 200, HEUR if "pcpart" in host else LD
        return 200, LD
    return fake

class A(unittest.TestCase):
    def setUp(self): self.c = appmod.app.test_client()
    def body(self, **kw):
        return dict(product={"id": "t1", "title": "Samsung Galaxy S25 Ultra", "models": ["256GB"]}, model_idx=0, refresh=True, **kw)
    def test_failures_named(self):
        fetcher.fetch = fake_factory({"amazon": "captcha", "ebay": "net", "temu": "empty"}); scraper.F.fetch = fetcher.fetch
        r = self.c.post("/api/scrape", json=self.body())
        j = r.get_json()
        self.assertEqual(r.status_code, 200); self.assertTrue(j["partial"])
        names = sorted(f["market"] for f in j["failed_markets"])
        self.assertEqual(names, ["Amazon", "Temu", "eBay"])
        self.assertIn("anti-bot", [f for f in j["failed_markets"] if f["key"] == "amazon"][0]["reason"])
        self.assertTrue(len(j["offers"]) > 20)
        self.assertEqual({o["key"] for o in j["offers"]} & {"amazon", "ebay", "temu"}, set())
    def test_all_ok_and_db(self):
        fetcher.fetch = fake_factory({}); scraper.F.fetch = fetcher.fetch
        r = self.c.post("/api/scrape", json=self.body()); j = r.get_json()
        self.assertEqual(r.status_code, 200, j)
        self.assertEqual({o["key"] for o in j["offers"]}, {m["key"] for m in MARKETS})
        dk = [o for o in j["offers"] if o["key"] == "digikala"][0]
        self.assertAlmostEqual(dk["price"], 750000000 / 10 / 1e6, places=1)
        r2 = self.c.post("/api/scrape", json={k: v for k, v in self.body().items() if k != "refresh"}).get_json()
        self.assertTrue(r2["cached"]); self.assertEqual(len(r2["offers"]), len(j["offers"]))
        g = self.c.get("/api/products/t1/offers").get_json(); self.assertEqual(len(g["offers"]), len(j["offers"]))
        self.assertTrue(self.c.get("/api/products").get_json()[0]["id"] == "t1")
    def test_bad_requests(self):
        self.assertEqual(self.c.post("/api/scrape", json={}).status_code, 400)
        self.assertEqual(self.c.post("/api/scrape", json={"query": "x y", "product_id": "z", "markets": ["nope"]}).status_code, 400)
    def test_ingest_from_browser_pages(self):
        fetcher.fetch = fake_factory({}); scraper.F.fetch = fetcher.fetch
        pl = self.c.get("/api/plan?q=Samsung%20Galaxy%20S25%20Ultra%20512GB%20Titanium%20Gray").get_json()
        self.assertEqual(len(pl["markets"]), len(MARKETS)); self.assertEqual(len(pl["markets"][0]["urls"]), 2)
        pages = [{"key": "amazon", "url": "https://amazon.com/s", "status": 200, "html": LD},
                 {"key": "ebay", "url": "https://ebay.com", "status": 403, "html": "<title>Access Denied</title>", "trace": "fetch 403 -> tab: loaded"},
                 {"key": "bestbuy", "status": 0, "html": "", "trace": "fetch failed: Failed to fetch"},
                 {"key": "flipkart", "status": 200, "html": HEUR.replace("Samsung Galaxy S25 Ultra 256GB Titanium", "Samsung Galaxy S25 Ultra 5G (Titanium Silverblue, 256 GB)")}]
        r = self.c.post("/api/ingest", json=dict(product={"id": "t2", "title": "Samsung Galaxy S25 Ultra", "models": ["256GB"]}, model_idx=0,
                                                 markets=["amazon", "ebay", "bestbuy", "flipkart", "torob"], pages=pages))
        j = r.get_json(); self.assertEqual(r.status_code, 200)
        self.assertEqual({f["key"]: f["kind"] for f in j["failed_markets"]}, {"ebay": "blocked", "bestbuy": "unreachable"})
        self.assertEqual(sorted(f["key"] for f in j["failed_markets"]), ["bestbuy", "ebay"])
        self.assertEqual(sorted({o["key"] for o in j["offers"]}), ["amazon", "flipkart", "torob"])
        why = {f["key"]: f["reason"] for f in j["failed_markets"]}
        self.assertIn("anti-bot", why["ebay"]); self.assertIn("browser", why["bestbuy"])
    def test_verdict_learning_and_updated(self):
        fetcher.fetch = fake_factory({}); scraper.F.fetch = fetcher.fetch
        j = self.c.post("/api/scrape", json=self.body()).get_json()
        o = [x for x in j["offers"] if x["key"] == "amazon"][0]
        self.assertIn(o["updated_kind"], ("first_seen", "price_change", "source")); self.assertTrue(o["updated_ts"])
        r = self.c.post("/api/match", json=dict(product_id="t1", key="amazon", url=o["url"], title=o["title"], verdict="rejected"))
        self.assertEqual(r.status_code, 200)
        j2 = self.c.post("/api/scrape", json=self.body()).get_json()
        self.assertTrue(all(x["match"] == "rejected" for x in j2["offers"] if x["key"] == "amazon" and x["title"] == o["title"]))
        self.assertEqual(self.c.post("/api/match", json={"verdict": "x"}).status_code, 400)
    def test_persian_matching(self):
        q = "Samsung Galaxy S25 Ultra 512GB Titanium Gray"
        self.assertEqual(scraper.match(q, "گوشی موبایل سامسونگ مدل Galaxy S25 Ultra دو سیم کارت ظرفیت 512 گیگابایت", True)[1][0], "confirmed")
        self.assertIsNone(scraper.match(q, "گوشی موبایل سامسونگ مدل Galaxy S25 دو سیم کارت ظرفیت 512 گیگابایت", True)[1])   # not Ultra
        self.assertIsNone(scraper.match(q, "Samsung Galaxy S25 Ultra Case 512GB", False)[1])
        self.assertEqual(scraper.ladder(q), ["Samsung Galaxy S25 Ultra 512GB", "Samsung Galaxy S25 Ultra"])
    def test_bare_fa_prices_and_embedded(self):
        h = '<div><a href="/product/dkp-1/x"><h3>گوشی موبایل سامسونگ مدل Galaxy S25 Ultra</h3></a><div><span>۷۵٬۰۰۰٬۰۰۰</span></div></div>'
        r = extract.extract_html(h, BY_KEY["digikala"], "https://www.digikala.com/")
        self.assertEqual((r[0]["price"], r[0]["currency"]), (75000000.0, "IRT"))
        nd = '<script id="__NEXT_DATA__" type="application/json">%s</script>' % json.dumps({"a": [{"persianTitle": "گوشی سامسونگ Galaxy S25 Ultra 512GB", "finalPrice": "75,500,000", "href": "/p/9"}]})
        self.assertEqual(extract.extract_html(nd, BY_KEY["technolife"], "https://www.technolife.com/")[0]["price"], 75500000.0)
if __name__ == "__main__": unittest.main(verbosity=2)
