import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["PM_DB"] = os.path.join(tempfile.mkdtemp(), "t.db")
os.environ.setdefault("PM_FX_POLL", "0")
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

TBD = json.dumps({"products_info": {"result": [
    {"shop_name": "دیجی‌شاپ", "price": 74000000, "page_url": "https://api.torob.com/r/1", "shop_text": "تهران"},
    {"shop_name": "موبایل‌سنتر", "price": 75000000, "page_url": "https://api.torob.com/r/2"}]}})
TORPAGE = '<script type="application/ld+json">%s</script>' % json.dumps({"@type": "Product", "name": "گوشی سامسونگ Galaxy S25 Ultra 256GB", "offers": {
    "@type": "AggregateOffer", "offers": [{"@type": "Offer", "price": 740000000, "priceCurrency": "IRR", "url": "https://api.torob.com/r/1", "seller": {"name": "دیجی‌شاپ"}},
                                         {"@type": "Offer", "price": 750000000, "priceCurrency": "IRR", "url": "https://api.torob.com/r/2", "seller": {"name": "موبایل‌سنتر"}}]}})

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
    def test_torob_seller_names(self):
        self.assertEqual(extract.seller_name({"shop_text": "در ۱۲ فروشگاه"}), "")
        self.assertEqual(extract.seller_name({"shop_text": "از 5 فروشگاه"}), "")
        self.assertEqual(extract.seller_name({"shop_text": "دیجی‌کالا"}), "دیجی‌کالا")
        self.assertEqual(extract.seller_name({"shop_name": "X shop", "shop_text": "در ۳ فروشگاه"}), "X shop")
        r = extract.from_json_sellers(json.loads(TBD), "https://torob.com/p/abc/", "IRT", "t")
        self.assertEqual([(i["seller"], i["price"]) for i in r], [("دیجی‌شاپ", 74000000.0), ("موبایل‌سنتر", 75000000.0)])
    def test_torob_rial_aligned_and_fallback(self):
        it = [dict(price=740000000.0, currency="IRR"), dict(price=750000000.0, currency="IRR")]
        scraper._align_units(it, 74000000.0)
        self.assertEqual((it[0]["price"], it[0]["currency"]), (74000000.0, "IRT"))
        fetcher.fetch = lambda *a, **k: (500, "oops"); scraper.F.fetch = fetcher.fetch
        out = scraper.torob_sellers([dict(title="Samsung Galaxy S25 Ultra 256GB", price=74e6, currency="IRT", url="https://torob.com/p/abcdef12/x/", prk="abcdef12", shops="در ۱۲ فروشگاه", seller="")], Q)
        self.assertEqual(out[0]["seller"], ""); self.assertIn("seller list not read", out[0]["note"])
    def test_match(self):
        self.assertEqual(scraper.match(Q, "Samsung Galaxy S25 Ultra 256GB Black")[1][0], "confirmed")
        self.assertIsNone(scraper.match(Q, "Samsung Galaxy S24 Ultra 512GB")[1])
        self.assertIsNone(scraper.match(Q, "Phone Case for Galaxy")[1])

import analytics
def _o(k, price, match="confirmed", region="IR"):
    return dict(key=k, marketplace=k, region=region, seller="s", title="t", url="u%s%s" % (k, price), price=price, match=match, updated_ts=None, updated_kind="first_seen")
class V8(unittest.TestCase):
    def test_anomaly_and_stats(self):
        offs = [_o("a", 100), _o("b", 101), _o("c", 99), _o("d", 102), _o("e", 98), _o("f", 10)]
        analytics.detect(offs, [])
        self.assertEqual([o["key"] for o in offs if o["anomaly"]], ["f"])
        an = analytics.analyze("v8p", 0, offs)
        self.assertEqual(an["stats"]["min"]["price"], 98); self.assertEqual(an["reports"][0]["side"], "min")
        self.assertTrue(an["reports"][0]["pending"]); self.assertIn("wmean", [m["id"] for m in an["methods"]])
        self.assertEqual(an["decision"]["veto"], "ACT"); self.assertTrue(98 <= an["decision"]["price"] <= 102)
    def test_label_overrides_and_wait(self):
        offs = [_o("a", 100), _o("b", 101), _o("c", 99), _o("d", 102), _o("e", 98), _o("f", 10)]
        analytics.detect(offs, [dict(key="f", url="uf10", price=10, label="normal", flagged=1)])
        self.assertFalse(any(o["anomaly"] for o in offs))
        an = analytics.analyze("v8q", 0, [_o("a", 100), _o("a", 101)])
        self.assertEqual(an["decision"]["veto"], "WAIT"); self.assertTrue(an["decision"]["needs"])
    def test_hold_and_endpoints(self):
        c = appmod.app.test_client()
        pid = c.post("/api/products", json=dict(title="Test Phone", models=["256GB"], cost=500, min_margin=5)).get_json()["id"]
        an = analytics.analyze(pid, 0, [_o(k, 100 + i) for i, k in enumerate("abcdef")])
        self.assertEqual(an["decision"]["veto"], "HOLD")
        self.assertEqual(c.post("/api/manual_offer", json=dict(product_id=pid, price=95000000, seller="x")).status_code, 200)
        self.assertEqual(c.post("/api/price_label", json=dict(product_id=pid, key="a", label="normal", price=1)).status_code, 200)
        self.assertEqual(c.post("/api/freshness", json=dict(hours=12)).get_json()["default_h"], 12)
        self.assertEqual(c.post("/api/decision", json=dict(product_id=pid, action="approve", price=120)).status_code, 200)
        self.assertEqual(c.delete("/api/products/" + pid).status_code, 200)

class V9(unittest.TestCase):
    def test_region_aware_detector(self):
        ir = [_o("t%d" % i, 100 + i) for i in range(6)]
        fo = [_o("amz", 70, region="US"), _o("ebay", 72, region="US"), _o("bb", 71, region="US"), _o("tmu", 69, region="US")]
        offs = ir + fo + [_o("bad", 400)]
        analytics.detect(offs, [])
        self.assertEqual([o["key"] for o in offs if o["anomaly"]], ["bad"])   # cheaper foreign prices are legitimate
    def test_floor_is_hard_and_hold_has_no_price(self):
        c = appmod.app.test_client()
        pid = c.post("/api/products", json=dict(title="Floor Phone", models=["1"], cost=90, min_margin=10, price=150, max_change=5)).get_json()["id"]
        d = analytics.analyze(pid, 0, [_o(k, 100 + i) for i, k in enumerate("abcdef")])["decision"]
        self.assertGreaterEqual(d["price"], 99 - 1e-6)   # 90*1.10 floor; 5% cap from 150 (=142.5) must not break it... market max caps below
        self.assertTrue(d["price"] is not None)
        pid2 = c.post("/api/products", json=dict(title="Hold Phone", models=["1"], cost=500)).get_json()["id"]
        self.assertIsNone(analytics.analyze(pid2, 0, [_o(k, 100 + i) for i, k in enumerate("abcdef")])["decision"]["price"])
    def test_fuzz_never_crashes(self):
        import random
        random.seed(3)
        for n in (0, 1, 2, 3, 5, 9, 30):
            for _ in range(20):
                offs = [_o("k%d" % random.randint(0, 4), random.choice([0.0, 1e-3, 50, 100, 101, 1e6]) * random.random() + .01,
                           random.choice(["confirmed", "probable", "unverified", "rejected"]), random.choice(["IR", "US"])) for _ in range(n)]
                an = analytics.analyze("fz", 0, offs)
                self.assertIn(an["decision"]["veto"], ("ACT", "WAIT", "HOLD"))
    def test_input_validation(self):
        c = appmod.app.test_client()
        self.assertEqual(c.post("/api/freshness", json=dict(hours=-3)).status_code, 400)
        self.assertEqual(c.post("/api/price_label", json=dict(product_id="x", key="a", label="normal", price="abc")).status_code, 400)
        self.assertEqual(c.post("/api/products", json=dict(title="Neg", cost=-5)).status_code, 400)

def fake_factory(fail):
    def fake(url, mode="fast", timeout=25, raw=False, direct=False):
        host = url.split("/")[2]
        if "tgju" in host: return 200, '<tr data-market-nameslug="price_dollar_rl" data-price="1,864,000">'
        if "er-api" in host: return 200, json.dumps({"rates": {"USD": 1, "EUR": .9}})
        if host == "torob.com" and "/p/" in url: return 200, TORPAGE
        if "api.digikala.com" in url: return 200, DK
        if "api.torob.com" in url and "base-product/details" in url: return 200, TBD
        if "api.torob.com" in url and "base-product/sellers" in url: return 404, "{}"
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
        return dict(product={"id": kw.pop("pid", "t1"), "title": "Samsung Galaxy S25 Ultra", "models": ["256GB"]}, model_idx=0, refresh=True, **kw)
    def test_failures_named(self):
        fetcher.fetch = fake_factory({"amazon": "captcha", "ebay": "net", "temu": "empty"}); scraper.F.fetch = fetcher.fetch
        r = self.c.post("/api/scrape", json=self.body(pid="t_fail"))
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
class N(unittest.TestCase):
    def setUp(self):
        self.c = appmod.app.test_client(); fetcher.fetch = fake_factory({}); scraper.F.fetch = fetcher.fetch
        import fx, db; fx.F = fetcher; self.fx, self.db = fx, db
        for k in ("usd_toman_auto", "usd_toman_manual", "usd_toman_fail", "cross_rates", "cross_fail"): db.set_setting(k, None)
    def test_fx_live_and_manual(self):
        s = self.fx.snapshot(); self.assertEqual((s["usd_toman"], s["source"]), (186400.0, "tgju.org"))
        r = self.c.post("/api/settings", json={"usd_toman_manual": 200000}); self.assertEqual(r.status_code, 200)
        self.assertEqual(self.c.get("/api/fx").get_json()["usd_toman"], 200000.0)
        self.assertEqual(self.c.post("/api/settings", json={"usd_toman_manual": 5}).status_code, 400)
        usd, toman = self.fx.convert(100, "USD", self.fx.snapshot()); self.assertEqual(toman, 20000000.0)
        self.assertEqual(self.fx.convert(750000000, "IRR", self.fx.snapshot())[1], 75000000.0)
    def test_proxy_settings_roundtrip(self):
        self.c.post("/api/settings", json={"proxy": {"enabled": True, "type": "socks5", "host": "127.0.0.1", "port": 10808, "user": "a", "pass": "p@ss"}})
        self.assertNotIn("pass", self.c.get("/api/settings").get_json()["proxy"])
        self.assertEqual(fetcher.proxy_url(self.db.get_setting("proxy")), "socks5://a:p%40ss@127.0.0.1:10808")
        self.c.post("/api/settings", json={"proxy": {"enabled": False}})
        self.assertIsNone(fetcher.proxy_url(self.db.get_setting("proxy")))
    def test_torob_sellers_and_ir_first_fields(self):
        r = self.c.post("/api/ingest", json=dict(product={"id": "t9", "title": "Samsung Galaxy S25 Ultra", "models": ["256GB"]}, model_idx=0,
                                                markets=["torob"], pages=[])).get_json()
        sellers = sorted(o["seller"] for o in r["offers"]); self.assertEqual(sellers, ["دیجی‌شاپ", "موبایل‌سنتر"])
        self.assertEqual({o["region"] for o in r["offers"]}, {"IR"}); self.assertAlmostEqual(r["offers"][0]["price"], 74.0, places=3)
        self.assertEqual(r["fx"]["source"], "tgju.org")
    def test_not_found_is_not_a_failure(self):
        pg = [{"key": "bh", "status": 200, "html": HEUR.replace("Samsung Galaxy S25 Ultra 256GB Titanium", "Samsung 16 Galaxy Book6 Ultra Laptop")}]
        r = self.c.post("/api/ingest", json=dict(product={"id": "t9", "title": "Samsung Galaxy S25 Ultra", "models": ["256GB"]}, model_idx=0, markets=["bh"], pages=pg))
        j = r.get_json(); self.assertEqual(r.status_code, 200); self.assertEqual(j["failed_markets"], []); self.assertEqual(j["not_found"][0]["key"], "bh")
        empty = [{"key": "bh", "status": 200, "html": "<html><body>" + "x " * 1500 + "<p>No results found for your search</p></body></html>"}]
        j = self.c.post("/api/ingest", json=dict(product={"id": "t9", "title": "A B", "models": ["x"]}, model_idx=0, markets=["bh"], pages=empty, dry=True)).get_json()
        self.assertEqual(j["not_found"][0]["kind"], "empty")
        tiny = [{"key": "bestbuy", "status": 200, "html": "<title>Access Denied</title>"}]
        j = self.c.post("/api/ingest", json=dict(product={"id": "t9", "title": "A B", "models": ["x"]}, model_idx=0, markets=["bestbuy"], pages=tiny, dry=True)).get_json()
        self.assertEqual(j["failed_markets"][0]["kind"], "blocked")
    def test_unit_fix_and_multi_page(self):
        snap = self.fx.snapshot()
        def o(k, p): return dict(key=k, region="IR", price=p, price_usd=p, price_orig=p, why="x")
        offs = [o("a", 70), o("a", 72), o("b", 71), o("c", 725), o("c", 730)]
        scraper.fix_units(offs, snap); self.assertAlmostEqual(offs[3]["price"], 72.5)
        ladder = scraper.ladder("Samsung Galaxy S25 Ultra 256GB Titanium Black", BY_KEY["asangsm"]); self.assertEqual(ladder[0], "سامسونگ گلکسی S25 اولترا")
        pages = [{"key": "amazon", "status": 200, "html": "<html></html>" * 400}, {"key": "amazon", "url": "https://amazon.com/s", "status": 200, "html": LD}]
        o2, f2, n2 = scraper.ingest("Samsung Galaxy S25 Ultra 256GB", pages, ["amazon"], snap); self.assertEqual((len(o2), f2), (1, []))


class V13(unittest.TestCase):
    def setUp(self):
        import db, fx, analytics
        db.init(); self.db, self.fx, self.an = db, fx, analytics
    def test_tgju_parsing_and_sanity(self):
        j = json.dumps({"current": {"price_dollar_rl": {"p": "1,864,000", "dp": "0.5", "dt": "low"}, "price_eur": {"p": "2,000,000", "dp": "1.1", "dt": "high"}}})
        d = self.fx._tgju_json_all(j)
        self.assertEqual(d["price_dollar_rl"], (1864000, -0.5)); self.assertEqual(d["price_eur"][0], 2000000)
        h = '<tr data-market-nameslug="price_dollar_rl" data-price="1,870,000"><tr data-market-nameslug="price_eur" data-price="2,010,000">'
        self.assertEqual(self.fx._tgju_html_all(h)["price_eur"][0], 2010000)
        self.assertEqual(self.fx._sane("JPY", 12500, 1864000, .0067), 12500)
        self.assertEqual(self.fx._sane("JPY", 125, 1864000, .0067), 12500)
        self.assertIsNone(self.fx._sane("EUR", 5, 1864000, 1.08))
    def test_live_poll_updates_history_and_rates(self):
        import time
        body = json.dumps({"current": {"price_dollar_rl": {"p": "1,900,000", "dp": "1", "dt": "high"}, "price_eur": {"p": "2,050,000"}, "geram18": {"p": "9,000,000"}}})
        orig = self.fx.F.fetch
        self.fx.F.fetch = lambda *a, **k: (200, body)
        try:
            self.fx.db.set_setting("usd_toman_manual", None)
            self.assertTrue(self.fx.poll_once())
            pub = self.fx.public(self.fx.snapshot())
        finally:
            self.fx.F.fetch = orig
        self.assertTrue(pub["live"]); self.assertEqual(pub["rates_rial"]["USD"], 1900000); self.assertEqual(pub["rates_rial"]["EUR"], 2050000)
        self.assertEqual(pub["changes"]["USD"], 1.0); self.assertEqual(pub["extras"]["GOLD18"], 9000000)
        self.assertGreaterEqual(len(self.fx.history("USD", 1)), 1)
        self.assertAlmostEqual(self.fx.snapshot()["cross"]["EUR"] * 1900000, 2050000, delta=2)
    def test_judge_scenarios_and_fx_linked_floor(self):
        import time
        now = time.time()
        self.db.upsert_product8(dict(id="pj", title="X", sku="-", models=["Default"], source="", cost=70.0, price=76.0, min_margin=3, max_change=10, fx_linked=True, cost_ref=150000.0))
        offs = [dict(key=["torob", "digikala", "emalls"][i % 3], marketplace="m", seller="s%d" % i, title="t", url="u%d" % i, price=p, match="confirmed", region="IR", why="", updated_ts=now)
                for i, p in enumerate([74, 75, 75.5, 76, 76.5, 77, 78, 79, 74.5, 75.2])]
        a = self.an.analyze("pj", 0, offs, now); d = a["decision"]
        self.assertIn(d["veto"], ("ACT", "WAIT", "HOLD"))
        if d["price"] is not None:
            self.assertGreaterEqual(d["price"], d["range"]["lo"] - 1e-9)
            self.assertIn(d["judge"]["grade"], "ABCD"); self.assertTrue(d["judge"]["checks"])
            self.assertEqual({s["name"] for s in d["scenarios"]} >= {"aggressive", "balanced", "premium"}, True)
        self.assertEqual(len(d["curve"]), 41); self.assertTrue(all(0 <= (c["idx"] or 0) <= 100 for c in d["curve"]))
        self.assertGreater(d["context"]["cost_eff"], 70.0)   # dollar rose since the cost was entered (150k -> live rate) -> replacement cost is higher
        json.dumps(a)
    def test_product_save_keeps_dollar_link(self):
        c = appmod.app.test_client()
        r = c.post("/api/products", json=dict(title="Dollar Phone", cost=50, fx_linked=True, models=["A"])); pid = r.get_json()["id"]
        p = next(x for x in c.get("/api/products").get_json() if x["id"] == pid)
        self.assertEqual(p["fx_linked"], 1); self.assertTrue(p["cost_ref"] and p["cost_ref"] > 0)
        ref = p["cost_ref"]; c.post("/api/products", json=dict(id=pid, title="Dollar Phone", cost=50, fx_linked=False, models=["A"]))
        p = next(x for x in c.get("/api/products").get_json() if x["id"] == pid); self.assertEqual((p["fx_linked"], p["cost_ref"]), (0, ref))
    def test_fx_endpoints(self):
        c = appmod.app.test_client()
        self.assertEqual(c.get("/api/fx").status_code, 200)
        self.assertIn("points", c.get("/api/fx/history?code=USD&days=7").get_json()); self.assertIsInstance(c.get("/api/fx/sparks").get_json(), dict)

if __name__ == "__main__": unittest.main(verbosity=2)
