import json, os, sqlite3, sys, tempfile, time, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("PM_DB", os.path.join(tempfile.mkdtemp(), "t.db"))
os.environ.setdefault("PM_FX_POLL", "0")
import app as appmod, db, audit

def offer(seller, price, url, title="Samsung Galaxy S25 Ultra 256GB", key="digikala", match="confirmed", cur="IRT", po=None):
    return dict(marketplace=key, key=key, seller=seller, title=title, url=url, image="", price_orig=price * 1e6 if po is None else po, currency=cur,
                price_usd=price, price=price, match=match, why="t")

class Audit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = db.PATH
        db.PATH = os.path.join(tempfile.mkdtemp(), "a.db"); db.init(); appmod.SN.init(); audit.init()
        db.upsert_product(dict(id="p1", title="Samsung Galaxy S25 Ultra", models=["256GB"]))
        base = "https://www.digikala.com/product/dkp-"
        cls.offers = [offer("A", 75, base + "1/"), offer("A", 75, base + "1/?utm_source=x"), offer("B", 75, base + "1/"),
                      offer("C", 76, base + "2/", "Samsung Galaxy S25 Ultra 512GB"), offer("D", -1, base + "3/"), offer("", 74, "bad-url"),
                      offer("E", 77, base + "4/", cur="XXX"), offer("F", 750, base + "5/", po=75e6)]
        db.save_run("p1", 0, "Samsung Galaxy S25 Ultra 256GB", ["digikala", "torob", "parstel"], cls.offers, [dict(key="torob", market="Torob", kind="blocked", reason="403")])
        cls.c = appmod.app.test_client()
        cls.run_ = cls.c.post("/api/audit/runs?wait=1", json={}).get_json()["data"]

    @classmethod
    def tearDownClass(cls):
        db.PATH = cls.old; audit._CACHE.clear()

    def get(self, path, code=200):
        r = self.c.get("/api/audit/" + path); self.assertEqual(r.status_code, code, r.get_data(as_text=True)[:300]); return r.get_json()

    def issues(self, **kw):
        return self.get("issues?page_size=200&" + "&".join("%s=%s" % x for x in kw.items()))["data"]

    def test_migration_idempotent_and_data_kept(self):
        before = audit.q("SELECT * FROM offers")
        audit.init(); audit.init()
        self.assertEqual(before, audit.q("SELECT * FROM offers"))

    def test_backup_of_existing_database(self):
        old = db.PATH; db.PATH = os.path.join(tempfile.mkdtemp(), "legacy.db")
        try:
            db.init(); db.upsert_product(dict(id="x", title="Legacy")); audit.init()
            self.assertTrue([f for f in os.listdir(os.path.dirname(db.PATH)) if ".bak-" in f])
            self.assertEqual(db.products()[0]["id"], "x")
        finally:
            db.PATH = old

    def test_detection(self):
        self.assertEqual(self.run_["status"], "Completed", self.run_)
        types = {i["issue_type"] for i in self.issues()}
        for t in ("Invalid Price", "Invalid URL", "Invalid Currency", "Missing Seller", "Variant Mismatch", "Duplicate Listing", "Currency Unit", "Failed Market", "Price Anomaly"):
            self.assertIn(t, types)
        self.assertNotIn("Not Found", types)

    def test_sellers_and_variants_not_merged(self):
        (g,) = self.get("duplicates")["data"]
        self.assertEqual({m["seller"] for m in g["evidence"]["members"]}, {"A"})

    def test_eligible_matches_pricing(self):
        an = self.c.get("/api/analysis?product_id=p1&model_idx=0").get_json()["analysis"]
        k = {x["id"]: x["value"] for x in self.get("overview")["data"]["kpis"]}
        self.assertEqual(k["eligible"], an["stats"]["n"]); self.assertEqual(k["raw"], len(self.offers))

    def test_scoring(self):
        s = self.get("dimensions")["data"]; d = {x["id"]: x for x in s["dimensions"]}
        self.assertIsNone(d["accuracy"]["score"])
        av = [x for x in s["dimensions"] if x["score"] is not None]
        self.assertAlmostEqual(s["overall"], sum(x["score"] * x["weight"] for x in av) / sum(x["weight"] for x in av), places=1)
        self.assertEqual(sum(audit.WEIGHTS.values()), 100)

    def test_empty_scope(self):
        d = self.get("overview?product_id=none")["data"]
        self.assertIsNone(d["score"]["overall"]); self.assertEqual(d["kpis"][0]["value"], 0); self.assertIsNone(d["kpis"][1]["value"])

    def test_actions_history_and_reopen(self):
        i = self.issues(issue_type="Invalid%20Price")[0]
        url = "/api/audit/issues/%d/actions" % i["id"]
        self.assertTrue(self.c.post(url, json=dict(action="status", status="Resolved", comment="x")).get_json()["ok"])
        self.c.post("/api/audit/runs?wait=1", json={})
        d = self.get("issues/%d" % i["id"])["data"]
        self.assertEqual(d["issue"]["status"], "Reopened"); self.assertEqual(d["issue"]["occurrences"], 2)
        self.assertEqual([h["action"] for h in d["history"]], ["detected", "status", "reopen"])
        with self.assertRaises(sqlite3.DatabaseError):
            with db.conn() as c: c.execute("DELETE FROM audit_issue_actions")
        self.assertEqual(len({x["id"] for x in self.issues()}), len(self.issues()))

    def test_impact_is_read_only(self):
        i = self.issues(issue_type="Duplicate%20Listing")[0]
        before = audit.q("SELECT * FROM offers")
        d = self.get("issues/%d" % i["id"])["data"]["impact"]
        self.assertIsNotNone(d); self.assertEqual(before, audit.q("SELECT * FROM offers"))

    def test_match_decision_is_reversible(self):
        i = self.issues(issue_type="Variant%20Mismatch")[0]
        url = "/api/audit/issues/%d/actions" % i["id"]
        self.c.post(url, json=dict(action="reject_match")); self.assertEqual(len(db.verdicts("p1")), 1)
        self.c.post(url, json=dict(action="undo")); self.assertEqual(len(db.verdicts("p1")), 0)

    def test_rules_versioned(self):
        r = self.c.put("/api/audit/rules/SELLER_REQUIRED", json=dict(enabled=False)).get_json()["data"]
        self.assertEqual(r["version"], 2)
        run = self.c.post("/api/audit/rules/SELLER_REQUIRED/run", json={}).get_json()["data"]
        self.assertEqual(run["failed"], 0)
        self.c.post("/api/audit/rules", json=dict(action="reset", confirm=True, rule_id="SELLER_REQUIRED"))
        self.assertEqual(audit.rules()["SELLER_REQUIRED"]["version"], 3)
        self.assertEqual(self.c.put("/api/audit/rules/SELLER_REQUIRED", json=dict(params=dict(sql="x"))).status_code, 400)

    def test_concurrent_identical_scope(self):
        a, made = audit.create_run(dict(days=7)); b, again = audit.create_run(dict(days=7))
        self.assertTrue(made); self.assertFalse(again); self.assertEqual(a, b); audit.execute(a)

    def test_api_validation_and_reads(self):
        for p in ("issues?sort=bad", "issues?page_size=999", "profiling?field=why", "overview?marketplace=nope", "overview?days=x"):
            self.get(p, 400)
        self.get("issues/999999", 404); self.get("lineage?offer_id=999999", 404)
        self.assertEqual(len(self.get("issues?page_size=2&page=2")["data"]), 2)
        for p in ("profiling", "profiling?mode=multi", "profiling?field=seller", "sources", "rules", "runs", "lineage?offer_id=1", "runs/%d?compare=%d" % (self.run_["id"], self.run_["id"])):
            self.get(p)
        for t in ("product", "variant", "marketplace", "validation", "trend", "issues"):
            self.get("reports?type=" + t)
            self.assertEqual(self.c.get("/api/audit/export?type=" + t).status_code, 200)
        src = {s["key"]: s for s in self.get("sources")["data"]}
        self.assertEqual((src["torob"]["failed"], src["torob"]["blocked"], src["parstel"]["failed"]), (1, 1, 0))

if __name__ == "__main__":
    unittest.main()
