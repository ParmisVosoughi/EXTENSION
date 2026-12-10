"""PriceMind backend. Run: python app.py  (http://127.0.0.1:8787)"""
import hashlib, os
from flask import Flask, jsonify, request
import db, scraper
from markets import MARKETS, BY_KEY

app = Flask(__name__)
TTL = int(os.environ.get("PM_CACHE_TTL", 900))

@app.after_request
def cors(r):
    r.headers["Access-Control-Allow-Origin"] = "*"
    r.headers["Access-Control-Allow-Headers"] = "Content-Type"
    r.headers["Access-Control-Allow-Methods"] = "GET,POST,OPTIONS"
    return r

@app.route("/api/<path:_>", methods=["OPTIONS"])
def opts(_):
    return ("", 204)

def err(status, code, msg, **extra):
    return jsonify(error=code, message=msg, **extra), status

@app.get("/api/health")
def health():
    return jsonify(ok=True, markets=len(MARKETS))

@app.get("/api/markets")
def markets():
    return jsonify([{k: m[k] for k in ("key", "name", "region", "currency", "mode")} for m in MARKETS])

@app.get("/api/products")
def products():
    return jsonify(db.products())

@app.post("/api/products")
def add_product():
    p = request.get_json(silent=True) or {}
    title = (p.get("title") or "").strip()
    if len(title) < 2:
        return err(400, "bad_request", "title is required")
    p["title"] = title[:200]
    p["id"] = p.get("id") or "p" + hashlib.sha1(title.lower().encode()).hexdigest()[:10]
    db.upsert_product(p)
    return jsonify(id=p["id"])

def shape(rid, ts, pid, mi, query, offers, failed, cached=False):
    return dict(product_id=pid, model_idx=mi, query=query, run_id=rid, scraped_at=ts, cached=cached,
                offers=learn(pid, offers), failed_markets=failed, history=db.history(pid, mi))

def resolve(b):
    """Common request parsing -> (pid, mi, query, keys) or an error response."""
    p = b.get("product") or {}
    pid, mi = b.get("product_id") or p.get("id"), int(b.get("model_idx") or 0)
    stored = {x["id"]: x for x in db.products()}
    if p.get("title"):
        pid = pid or "p" + hashlib.sha1(p["title"].lower().encode()).hexdigest()[:10]
        p["id"] = pid
        db.upsert_product(p); stored[pid] = p
    prod = stored.get(pid)
    query = (b.get("query") or "").strip()
    if not query and prod:
        models = prod.get("models") or ["Default"]
        m = models[mi] if mi < len(models) else "Default"
        query = (prod["title"] + ("" if m == "Default" else " " + m)).strip()
    if not query or not pid:
        return err(400, "bad_request", "product (id+title) or query is required")
    keys = b.get("markets") or [m["key"] for m in MARKETS]
    bad = [k for k in keys if k not in BY_KEY]
    if bad:
        return err(400, "unknown_market", "Unknown market key(s): " + ", ".join(bad))
    return pid, mi, query, keys

def sig(title):
    return " ".join(sorted(scraper.tokens(title)))

def learn(pid, offers):
    """Apply the user's past confirm/reject decisions: same url, or same market + near-identical title tokens (Jaccard>=.85)."""
    vs = db.verdicts(pid)
    if not vs:
        return offers
    for o in offers:
        ot = scraper.tokens(o["title"])
        for v in vs:
            if v["key"] != o["key"]:
                continue
            vt = set(v["sig"].split())
            if v["url"] == o["url"] or (ot and vt and len(ot & vt) / len(ot | vt) >= .85):
                o["match"] = v["verdict"]
                o["why"] = "Manually %s by you (learned)" % v["verdict"]
                break
    return offers

@app.post("/api/match")
def set_match():
    b = request.get_json(silent=True) or {}
    pid, v = b.get("product_id"), b.get("verdict")
    if not pid or not b.get("key") or not b.get("title") or v not in ("confirmed", "rejected", "clear"):
        return err(400, "bad_request", "product_id, key, title and verdict (confirmed|rejected|clear) are required")
    db.add_verdict(pid, b["key"], b.get("url") or "", b["title"], sig(b["title"]), v)
    return jsonify(ok=True)

def respond(pid, mi, query, keys, offers, failed):
    offers = learn(pid, offers)
    rid, ts = db.save_run(pid, mi, query, keys, offers, failed)
    body = shape(rid, ts, pid, mi, query, db.run_offers(rid), failed)
    body["failed_markets"] = failed
    if failed and not body["offers"]:   # total failure only; partial results are a normal 200
        names = ", ".join(f["market"] for f in failed)
        return err(502, "extraction_failed", "Could not extract product data from: " + names,
                   **{k: v for k, v in body.items() if k != "failed_markets"}, failed_markets=failed)
    return jsonify(ok=True, partial=bool(failed), **body)

@app.get("/api/plan")
def plan():
    q = (request.args.get("q") or "").strip()
    if not q:
        return err(400, "bad_request", "q is required")
    return jsonify(query=q, markets=[dict(key=m["key"], name=m["name"], render=m["render"], api=bool(m["api"]),
                                          urls=[scraper.url_for(m, s) for s in scraper.ladder(q)]) for m in MARKETS])

@app.post("/api/ingest")
def ingest():
    """The dashboard loads each market page in the user's own browser and posts the HTML here."""
    b = request.get_json(silent=True) or {}
    r = resolve(b)
    if not isinstance(r, tuple) or len(r) != 4:
        return r
    pid, mi, query, keys = r
    pages = {x.get("key"): x for x in (b.get("pages") or []) if isinstance(x, dict)}
    offers, failed = scraper.ingest(query, pages, keys)
    return respond(pid, mi, query, keys, offers, failed)

@app.post("/api/scrape")
def scrape():
    b = request.get_json(silent=True) or {}
    r = resolve(b)
    if not isinstance(r, tuple) or len(r) != 4:
        return r
    pid, mi, query, keys = r
    if not b.get("refresh"):
        c = db.cached_run(pid, mi, query, keys, TTL)
        if c:
            return jsonify(ok=True, **shape(c[0], c[1], pid, mi, query, db.run_offers(c[0]), [], True))
    offers, failed = scraper.scrape_all(query, keys)
    return respond(pid, mi, query, keys, offers, failed)

@app.get("/api/products/<pid>/offers")
def offers(pid):
    mi = int(request.args.get("model_idx", 0))
    with db.conn() as c:
        r = c.execute("SELECT id,ts,failed FROM runs WHERE product_id=? AND model_idx=? ORDER BY ts DESC LIMIT 1", (pid, mi)).fetchone()
    if not r:
        return err(404, "not_found", "No scrape run stored for this product yet")
    import json
    return jsonify(run_id=r["id"], scraped_at=r["ts"], offers=db.run_offers(r["id"]), failed_markets=json.loads(r["failed"]))

@app.get("/api/products/<pid>/history")
def hist(pid):
    return jsonify(db.history(pid, int(request.args.get("model_idx", 0))))

db.init()
if __name__ == "__main__":
    app.run("127.0.0.1", int(os.environ.get("PM_PORT", 8787)), threaded=True)
