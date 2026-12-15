"""Test helper: backend on :8799 with a fake network, pre-seeded with two products (used by tests/frontend_harness.js)."""
import os, sys, tempfile, time
os.environ["PM_DB"] = os.path.join(tempfile.mkdtemp(), "h.db"); os.environ["PM_FX_POLL"] = "0"
sys.path.insert(0, os.path.dirname(__file__)); sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import test_backend as TB, fetcher, scraper, db, app as A
fetcher.fetch = scraper.F.fetch = TB.fake_factory({})
c = A.app.test_client()
for pid, models in (("h1", ["256GB", "512GB"]), ("h2", ["256GB", "512GB"])):
    for mi in range(len(models) if pid == "h1" else 1):
        c.post("/api/scrape", json=dict(product=dict(id=pid, title="Samsung Galaxy S25 Ultra", models=models), model_idx=mi, refresh=True))
with db.conn() as k:   # h2 is stale on purpose
    k.execute("UPDATE snapshots SET fetched_ts=? WHERE product_id='h2'", (time.time() - 5000,)); k.execute("UPDATE runs SET ts=? WHERE product_id='h2'", (time.time() - 5000,))
A.app.run("127.0.0.1", 8799, threaded=True)
