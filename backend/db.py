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
CREATE TABLE IF NOT EXISTS offer_state(url TEXT PRIMARY KEY,price REAL,first_ts REAL,changed_ts REAL,last_ts REAL);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY,v TEXT);
CREATE TABLE IF NOT EXISTS verdicts(id INTEGER PRIMARY KEY AUTOINCREMENT,product_id TEXT,key TEXT,url TEXT,title TEXT,sig TEXT,verdict TEXT,ts REAL);
CREATE INDEX IF NOT EXISTS ix_verd ON verdicts(product_id,key);
CREATE INDEX IF NOT EXISTS ix_offers_run ON offers(run_id);CREATE INDEX IF NOT EXISTS ix_runs_p ON runs(product_id,model_idx,ts);""")
    with conn() as c:
        try: c.execute("ALTER TABLE offers ADD COLUMN src_ts REAL")
        except sqlite3.OperationalError: pass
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
        c.executemany("INSERT INTO offers(run_id,product_id,marketplace,key,seller,title,url,image,price_orig,currency,price_usd,price,match,why,ts,src_ts) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      [(rid, pid, o["marketplace"], o["key"], o["seller"], o["title"], o["url"], o["image"], o["price_orig"], o["currency"], o["price_usd"], o["price"], o["match"], o["why"], ts, o.get("src_ts")) for o in offers])
        for o in offers:   # remember when each listing's price last changed
            r = c.execute("SELECT price FROM offer_state WHERE url=?", (o["url"],)).fetchone()
            if not r:
                c.execute("INSERT INTO offer_state VALUES(?,?,?,?,?)", (o["url"], o["price"], ts, ts, ts))
            elif abs(r["price"] - o["price"]) > 1e-9:
                c.execute("UPDATE offer_state SET price=?,changed_ts=?,last_ts=? WHERE url=?", (o["price"], ts, ts, o["url"]))
            else:
                c.execute("UPDATE offer_state SET last_ts=? WHERE url=?", (ts, o["url"]))
    return rid, ts
def run_offers(rid):
    with conn() as c:
        rows = [dict(r) for r in c.execute("""SELECT o.*,s.first_ts,s.changed_ts FROM offers o LEFT JOIN offer_state s ON s.url=o.url
                                              WHERE o.run_id=? ORDER BY o.id""", (rid,))]
    for r in rows:   # best available "last updated" time: marketplace-reported > last price change > first seen
        r["updated_ts"], r["updated_kind"] = ((r["src_ts"], "source") if r.get("src_ts") else
                                             (r["changed_ts"], "price_change" if r["changed_ts"] and r["first_ts"] and r["changed_ts"] > r["first_ts"] else "first_seen"))
    return rows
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

def add_verdict(pid, key, url, title, sig, verdict):
    with _lock, conn() as c:
        c.execute("DELETE FROM verdicts WHERE product_id=? AND key=? AND (url=? OR sig=?)", (pid, key, url, sig))
        if verdict in ("confirmed", "rejected"):
            c.execute("INSERT INTO verdicts(product_id,key,url,title,sig,verdict,ts) VALUES(?,?,?,?,?,?,?)", (pid, key, url, title, sig, verdict, time.time()))
def verdicts(pid):
    with conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM verdicts WHERE product_id=?", (pid,))]

def get_setting(k, default=None):
    with conn() as c:
        r = c.execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone()
    return json.loads(r["v"]) if r else default
def set_setting(k, v):
    with _lock, conn() as c:
        if v is None:
            c.execute("DELETE FROM settings WHERE k=?", (k,))
        else:
            c.execute("INSERT INTO settings(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, json.dumps(v)))
