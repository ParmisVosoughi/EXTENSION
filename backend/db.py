import json, os, sqlite3, threading, time
PATH = os.environ.get("PM_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "pricemind.db"))
_lock = threading.Lock()
def conn():
    c = sqlite3.connect(PATH, timeout=30); c.row_factory = sqlite3.Row; return c
def init():
    with conn() as c:
        c.executescript("""
CREATE TABLE IF NOT EXISTS products(id TEXT PRIMARY KEY,title TEXT NOT NULL,sku TEXT DEFAULT '-',models TEXT DEFAULT '[]',source TEXT DEFAULT '',created REAL);
CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY AUTOINCREMENT,product_id TEXT,model_idx INTEGER,query TEXT,ts REAL,ok INTEGER,failed TEXT,markets TEXT);
CREATE TABLE IF NOT EXISTS offers(id INTEGER PRIMARY KEY AUTOINCREMENT,run_id INTEGER,product_id TEXT,marketplace TEXT,key TEXT,seller TEXT,title TEXT,url TEXT,image TEXT,
 price_orig REAL,currency TEXT,price_usd REAL,price REAL,match TEXT,why TEXT,ts REAL);
CREATE INDEX IF NOT EXISTS ix_offers_run ON offers(run_id);CREATE INDEX IF NOT EXISTS ix_runs_p ON runs(product_id,model_idx,ts);""")
def upsert_product(p):
    with _lock, conn() as c:
        c.execute("INSERT INTO products(id,title,sku,models,source,created) VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title,sku=excluded.sku,models=excluded.models,source=CASE WHEN excluded.source!='' THEN excluded.source ELSE source END",
                  (p["id"], p["title"], p.get("sku") or "-", json.dumps(p.get("models") or ["Default"]), p.get("source") or "", time.time()))
def products():
    with conn() as c:
        return [dict(id=r["id"], title=r["title"], sku=r["sku"], models=json.loads(r["models"]), source=r["source"])
                for r in c.execute("SELECT * FROM products ORDER BY created")]
def save_run(pid, mi, query, markets, offers, failed):
    ts = time.time()
    with _lock, conn() as c:
        rid = c.execute("INSERT INTO runs(product_id,model_idx,query,ts,ok,failed,markets) VALUES(?,?,?,?,?,?,?)",
                        (pid, mi, query, ts, 0 if failed else 1, json.dumps(failed), json.dumps(markets))).lastrowid
        c.executemany("INSERT INTO offers(run_id,product_id,marketplace,key,seller,title,url,image,price_orig,currency,price_usd,price,match,why,ts) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      [(rid, pid, o["marketplace"], o["key"], o["seller"], o["title"], o["url"], o["image"], o["price_orig"], o["currency"], o["price_usd"], o["price"], o["match"], o["why"], ts) for o in offers])
    return rid, ts
def run_offers(rid):
    with conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM offers WHERE run_id=? ORDER BY id", (rid,))]
def cached_run(pid, mi, query, markets, ttl):
    with conn() as c:
        r = c.execute("SELECT * FROM runs WHERE product_id=? AND model_idx=? AND query=? AND markets=? AND ok=1 AND ts>? ORDER BY ts DESC LIMIT 1",
                      (pid, mi, query, json.dumps(markets), time.time() - ttl)).fetchone()
    return (r["id"], r["ts"]) if r else None
def history(pid, mi):
    with conn() as c:
        rows = c.execute("SELECT r.ts, o.price FROM runs r JOIN offers o ON o.run_id=r.id WHERE r.product_id=? AND r.model_idx=? ORDER BY r.ts", (pid, mi)).fetchall()
    by = {}
    for r in rows:
        by.setdefault(r["ts"], []).append(r["price"])
    out = []
    for ts, v in sorted(by.items()):
        v.sort(); n = len(v); out.append(dict(ts=ts, median=v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2, offers=n))
    return out
