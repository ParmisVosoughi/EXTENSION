import json, os, shutil, sys, tempfile, threading, time, unittest
sys.path.insert(0, os.path.dirname(__file__)); sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import test_backend as TB
import db, fetcher, scraper, analytics, snapshots as SN, app as appmod

def setup_fetch(calls, **kw):
    f = TB.fake_factory(kw)
    def w(*a, **k):
        calls.append(1); return f(*a, **k)
    fetcher.fetch = w; scraper.F.fetch = w
def body(pid, **kw): return dict(product={"id": pid, "title": "Samsung Galaxy S25 Ultra", "models": ["256GB", "512GB"]}, model_idx=kw.pop("mi", 0), **kw)
def nruns(pid, mi=0):
    with db.conn() as c: return c.execute("SELECT COUNT(*) FROM runs WHERE product_id=? AND model_idx=?", (pid, mi)).fetchone()[0]

class S(unittest.TestCase):
    def setUp(self): self.c = appmod.app.test_client()
    def test_1_persist_and_instant_read_without_scraping(self):
        calls = []; setup_fetch(calls)
        j = self.c.post("/api/scrape", json=body("s1", refresh=True)).get_json(); self.assertTrue(j["ok"])
        n = len(calls); self.assertTrue(n > 0)
        fetcher.fetch = scraper.F.fetch = lambda *a, **k: (_ for _ in ()).throw(AssertionError("scraper must not run"))   # simulate "extension reopened"
        t0 = time.time(); g = self.c.get("/api/snapshot?product_id=s1&model_idx=0").get_json()
        self.assertTrue(time.time() - t0 < .5); self.assertTrue(g["cached"]); self.assertEqual(len(g["offers"]), len(j["offers"]))
        self.assertIn("analysis", g); self.assertEqual(g["meta"]["status"], "ok"); self.assertFalse(g["meta"]["stale"])
        self.assertEqual(len(calls), n)
    def test_2_models_independent(self):
        calls = []; setup_fetch(calls)
        self.c.post("/api/scrape", json=body("s2", refresh=True, mi=0)); 
        self.assertEqual(self.c.get("/api/snapshot?product_id=s2&model_idx=1").status_code, 404)   # model 1 never scraped: only it would scrape
        self.c.post("/api/scrape", json=body("s2", refresh=True, mi=1))
        self.assertEqual(self.c.get("/api/snapshot?product_id=s2&model_idx=1").status_code, 200)
    def test_3_market_config_separates_cache(self):
        calls = []; setup_fetch(calls)
        self.c.post("/api/scrape", json=body("s3", refresh=True, cfg="torob,digikala"))
        self.assertEqual(self.c.get("/api/snapshot?product_id=s3&model_idx=0&cfg=torob,digikala").status_code, 200)
        self.assertEqual(self.c.get("/api/snapshot?product_id=s3&model_idx=0&cfg=amazon,ebay").status_code, 404)
        g = self.c.get("/api/snapshot?product_id=s3&model_idx=0&cfg=torob,digikala").get_json()
        self.assertTrue({o["key"] for o in g["offers"]} <= {"torob", "digikala", "manual"})
    def test_4_identical_refresh_not_duplicated(self):
        calls = []; setup_fetch(calls)
        self.c.post("/api/scrape", json=body("s4", refresh=True)); a = nruns("s4")
        f1 = self.c.get("/api/snapshot?product_id=s4&model_idx=0").get_json()["meta"]["fetched_ts"]; time.sleep(.05)
        self.c.post("/api/scrape", json=body("s4", refresh=True))
        self.assertEqual(nruns("s4"), a)
        self.assertTrue(self.c.get("/api/snapshot?product_id=s4&model_idx=0").get_json()["meta"]["fetched_ts"] > f1)
    def test_5_failure_keeps_good_data(self):
        calls = []; setup_fetch(calls); self.c.post("/api/scrape", json=body("s5", refresh=True))
        before = self.c.get("/api/snapshot?product_id=s5&model_idx=0").get_json()
        orig = scraper.scrape_all
        scraper.scrape_all = lambda q, k, s: ([], [dict(market="Amazon", key="amazon", reason="net", kind="unreachable", url="")], [])
        try: r = self.c.post("/api/scrape", json=body("s5", refresh=True))
        finally: scraper.scrape_all = orig
        self.assertEqual(r.status_code, 502)
        after = self.c.get("/api/snapshot?product_id=s5&model_idx=0").get_json()
        self.assertEqual(len(after["offers"]), len(before["offers"])); self.assertEqual(after["meta"]["status"], "error"); self.assertTrue(after["meta"]["error"])
        self.assertEqual(nruns("s5"), 1)
    def test_6_partial_failure_carries_previous_market(self):
        calls = []; setup_fetch(calls); self.c.post("/api/scrape", json=body("s6", refresh=True))
        setup_fetch(calls, amazon="net"); j = self.c.post("/api/scrape", json=body("s6", refresh=True)).get_json()
        self.assertTrue(j["partial"]); self.assertIn("amazon", {o["key"] for o in j["offers"]}); self.assertEqual([f["key"] for f in j["failed_markets"]], ["amazon"])
    def test_7_single_flight_lease_and_dedupe(self):
        ok, j = SN.claim("s7", 0); self.assertTrue(ok); ok2, _ = SN.claim("s7", 0); self.assertFalse(ok2)
        self.assertTrue(SN.updating("s7", 0)); self.assertFalse(SN.updating("s7", 1))   # other model unaffected
        SN.release("s7", 0, j["id"]); self.assertTrue(SN.claim("s7", 0)[0]); SN.release("s7", 0)
        calls = []; setup_fetch(calls); res = []
        ts = [threading.Thread(target=lambda: res.append(appmod.app.test_client().post("/api/scrape", json=body("s7", refresh=True)).status_code)) for _ in range(4)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(sorted(res), [200] * 4); self.assertEqual(nruns("s7"), 1)   # four simultaneous requests -> one scrape, one stored run
        n1 = len(calls); self.assertTrue(n1 <= 60)
    def test_8_parallel_products(self):
        calls = []; setup_fetch(calls); res = []
        ts = [threading.Thread(target=lambda i=i: res.append(appmod.app.test_client().post("/api/scrape", json=body("sp%d" % i, refresh=True)).status_code)) for i in range(4)]
        [t.start() for t in ts]; [t.join() for t in ts]; self.assertEqual(res, [200] * 4)
    def test_9_analysis_not_recomputed_per_read(self):
        calls = []; setup_fetch(calls); self.c.post("/api/scrape", json=body("s9", refresh=True))
        n = [0]; orig = analytics.analyze
        def cnt(*a, **k): n[0] += 1; return orig(*a, **k)
        analytics.analyze = cnt
        try:
            for _ in range(30): self.assertEqual(self.c.get("/api/analysis?product_id=s9&model_idx=0").status_code, 200)
            self.assertEqual(n[0], 0)
            self.c.post("/api/products", json={"id": "s9", "title": "Samsung Galaxy S25 Ultra", "models": ["256GB", "512GB"], "cost": 50, "price": 80})   # economics changed -> re-derive once
            self.c.get("/api/snapshot?product_id=s9&model_idx=0"); self.c.get("/api/snapshot?product_id=s9&model_idx=0")
            self.assertEqual(n[0], 1)
        finally: analytics.analyze = orig
    def test_10_legacy_run_backfills_snapshot(self):
        calls = []; setup_fetch(calls); self.c.post("/api/scrape", json=body("s10", refresh=True))
        with db.conn() as c: c.execute("DELETE FROM snapshots WHERE product_id='s10'")
        g = self.c.get("/api/snapshot?product_id=s10&model_idx=0")
        self.assertEqual(g.status_code, 200); self.assertTrue(len(g.get_json()["offers"]) > 10)
    def test_11_speed_and_policy(self):
        calls = []; setup_fetch(calls); self.c.post("/api/scrape", json=body("s11", refresh=True))
        t0 = time.time()
        for _ in range(100): self.c.get("/api/snapshot?product_id=s11&model_idx=0")
        self.assertTrue((time.time() - t0) / 100 < .05, "snapshot read must be fast")
        self.assertEqual(self.c.post("/api/refresh_policy", json={"ttl_s": 60, "sources": {"torob": 45}}).get_json()["ttl_s"], 60)
        self.assertEqual(self.c.post("/api/refresh_policy", json={"ttl_s": 1}).status_code, 400)
        m = self.c.get("/api/snapshots").get_json(); self.assertEqual(m["policy"]["sources"]["torob"], 45)
        self.c.post("/api/refresh_policy", json={"ttl_s": 900, "sources": {}})
    def test_12_live_refresh_updates_snapshot_without_duplicates(self):
        calls = []; setup_fetch(calls); self.c.post("/api/scrape", json=body("s12", refresh=True)); a = nruns("s12")
        appmod.LAST.clear(); db.set_setting("refresh_policy", {"api_sec": 5, "http_sec": 5})
        with db.conn() as c: c.execute("UPDATE snapshots SET fetched_ts=1,live_ts=1 WHERE product_id='s12'")
        appmod.live_refresh("s12", 0, "Samsung Galaxy S25 Ultra 256GB")
        self.assertEqual(nruns("s12"), a)   # same prices -> no new run
        self.assertTrue(self.c.get("/api/snapshot?product_id=s12&model_idx=0").get_json()["meta"]["live_ts"] > 1)
        db.set_setting("refresh_policy", None)
    def test_13_existing_db_untouched(self):
        src = os.path.join(os.path.dirname(__file__), "..", "pricemind.db")
        if not os.path.exists(src) or not os.path.getsize(src): return
        d = os.path.join(tempfile.mkdtemp(), "c.db"); shutil.copy(src, d)
        import sqlite3
        def counts(p):
            c = sqlite3.connect(p); r = {t: c.execute("SELECT COUNT(*) FROM " + t).fetchone()[0] for t in ("products", "runs", "offers", "settings", "labels", "verdicts")}; c.close(); return r
        b = counts(d); old = db.PATH; db.PATH = d
        try: db.init(); SN.init()
        finally: db.PATH = old
        self.assertEqual(counts(d), b)
if __name__ == "__main__": unittest.main()
