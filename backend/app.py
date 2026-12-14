"""PriceMind backend. Run: python app.py  (http://127.0.0.1:8787)"""
import hashlib, os, threading, uuid
from flask import Flask, jsonify, request
import db, fx, scraper, analytics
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
    return jsonify(db.products8())

@app.post("/api/products")
def add_product():
    p = request.get_json(silent=True) or {}
    title = (p.get("title") or "").strip()
    if len(title) < 2:
        return err(400, "bad_request", "title is required")
    p["title"] = title[:200]
    p["id"] = p.get("id") or "p" + hashlib.sha1(title.lower().encode()).hexdigest()[:10]
    for k in ("cost", "price", "min_margin", "max_change"):
        v = db._f(p.get(k))
        if v is not None and v < 0:
            return err(400, "bad_request", k + " cannot be negative")
        if k == "min_margin" and v is not None and v > 90 or k == "max_change" and v is not None and not 0 < v <= 100:
            return err(400, "bad_request", k + " is out of range")
    p["models"] = [str(x).strip() for x in (p.get("models") or []) if str(x).strip()] or ["Default"]
    old = next((x for x in db.products8() if x["id"] == p["id"]), None)
    p["fx_linked"] = bool(p.get("fx_linked"))
    cost = db._f(p.get("cost"))
    if cost and (not old or old.get("cost") != cost or not old.get("cost_ref")):
        p["cost_ref"] = fx.get_usd_toman()["value"]      # dollar rate at the moment the cost was entered (basis of the replacement-cost floor)
    else:
        p["cost_ref"] = old.get("cost_ref") if old else None
    db.upsert_product8(p)
    return jsonify(id=p["id"])

@app.delete("/api/products/<pid>")
def del_product(pid):
    db.delete_product(pid)
    return jsonify(ok=True)

def shape(rid, ts, pid, mi, query, offers, failed, cached=False):
    for o in offers:
        o["region"] = (BY_KEY.get(o["key"]) or {"region": "MAN"})["region"]
    return dict(product_id=pid, model_idx=mi, query=query, run_id=rid, scraped_at=ts, cached=cached,
                offers=learn(pid, offers), failed_markets=failed, history=db.history(pid, mi))

def resolve(b):
    """Common request parsing -> (pid, mi, query, keys) or an error response."""
    p = b.get("product") or {}
    pid, mi = b.get("product_id") or p.get("id"), int(b.get("model_idx") or 0)
    stored = {x["id"]: x for x in db.products8()}
    if p.get("title"):
        pid = pid or "p" + hashlib.sha1(p["title"].lower().encode()).hexdigest()[:10]
        p["id"] = pid
        db.upsert_product(p); stored[pid] = p
    prod = stored.get(pid)
    query = (b.get("query") or "").strip()
    fa = ((p.get("title_fa") if "title_fa" in p else (prod or {}).get("title_fa")) or "").strip()
    if not query and prod:
        models = prod.get("models") or ["Default"]
        m = models[mi] if mi < len(models) else "Default"
        query = (prod["title"] + ("" if m == "Default" else " " + m)).strip()
        if fa:
            query += " | " + fa + ("" if m == "Default" else " " + m)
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

def manual_offers(pid, mi, snap):
    out = []
    for m in db.manual(pid, mi):
        usd, toman = fx.convert(m["price"], "IRT", snap)
        out.append(dict(marketplace=m["marketplace"] or "Manual", key="manual", region="MAN", seller=m["seller"] or "manual entry", title="(manual) " + (m["seller"] or ""),
                        url=m["url"] or "manual:%s" % m["id"], image="", price_orig=m["price"], currency="IRT", price_usd=round(usd, 4), price=round(toman / 1e6, 4),
                        match="confirmed", why="Entered manually by you", src_ts=m["ts"]))
    return out

def respond(pid, mi, query, keys, offers, failed, notfound, snap):
    offers = learn(pid, offers) + manual_offers(pid, mi, snap)
    prev = db.last_two_runs(pid, mi)
    rid, ts = db.save_run(pid, mi, query, keys, offers, failed)
    body = shape(rid, ts, pid, mi, query, db.run_offers(rid), failed)
    body.update(failed_markets=failed, not_found=notfound, fx=fx.public(snap))
    try:
        body["analysis"] = analytics.analyze(pid, mi, body["offers"])
        title = (next((p["title"] for p in db.products() if p["id"] == pid), "") or "")[:40]
        analytics.events_for(pid, mi, db.run_offers(prev[0]) if prev else [], body["offers"], body["analysis"], title)
    except Exception as e:   # analytics must never break the scrape result
        body["analysis_error"] = str(e)
    if failed and not body["offers"] and not notfound:   # total failure only; partial results are a normal 200
        names = ", ".join(f["market"] for f in failed)
        return err(502, "extraction_failed", "Could not extract product data from: " + names,
                   **{k: v for k, v in body.items() if k != "failed_markets"}, failed_markets=failed)
    return jsonify(ok=True, partial=bool(failed), **body)

@app.get("/api/settings")
def get_settings():
    p = dict(db.get_setting("proxy") or {})
    p.pop("pass", None)
    return jsonify(proxy=p, usd_toman_manual=db.get_setting("usd_toman_manual"), fx=fx.public(fx.snapshot()))

@app.post("/api/settings")
def set_settings():
    b = request.get_json(silent=True) or {}
    if "proxy" in b:
        p = b["proxy"] or {}
        old = db.get_setting("proxy") or {}
        if p and not p.get("pass") and p.get("keep_pass"):
            p["pass"] = old.get("pass", "")
        p.pop("keep_pass", None)
        db.set_setting("proxy", p or None)
    if "usd_toman_manual" in b:
        v = b["usd_toman_manual"]
        try:
            v = float(v) if v not in (None, "", 0) else None
        except (TypeError, ValueError):
            return err(400, "bad_request", "usd_toman_manual must be a number (Toman per 1 USD) or empty")
        if v is not None and not 10_000 <= v <= 2_000_000:
            return err(400, "bad_request", "USD rate must be between 10,000 and 2,000,000 Toman")
        db.set_setting("usd_toman_manual", v)
    return jsonify(ok=True)

@app.get("/api/fx")
def get_fx():
    fx.ensure_poller()
    return jsonify(fx.public(fx.snapshot(refresh=request.args.get("refresh") == "1")))

@app.get("/api/fx/history")
def fx_history():
    code = (request.args.get("code") or "USD").upper()
    days = max(1, min(400, int(request.args.get("days") or 30)))
    return jsonify(code=code, days=days, points=fx.history(code, days), change=fx.change_pct(code, days * 24))

@app.get("/api/fx/sparks")
def fx_sparks():
    return jsonify(fx.sparks(int(request.args.get("days") or 7)))

@app.get("/api/plan")
def plan():
    q = (request.args.get("q") or "").strip()
    if not q:
        return err(400, "bad_request", "q is required")
    return jsonify(query=q, markets=[dict(key=m["key"], name=m["name"], render=m["render"], api=bool(m["api"]), region=m["region"],
                                          urls=[scraper.url_for(m, s) for s in scraper.ladder(q, m)]) for m in MARKETS])

PAGES = {}   # token -> pages posted so far (lets the dashboard add retry pages without re-uploading everything)

@app.post("/api/ingest")
def ingest():
    """The dashboard loads each market page in the user's own browser and posts the HTML here."""
    b = request.get_json(silent=True) or {}
    r = resolve(b)
    if not isinstance(r, tuple) or len(r) != 4:
        return r
    pid, mi, query, keys = r
    tok = b.get("token") or uuid.uuid4().hex
    pages = PAGES.pop(tok, []) + [x for x in (b.get("pages") or []) if isinstance(x, dict)]
    PAGES[tok] = pages
    while len(PAGES) > 4:
        PAGES.pop(next(iter(PAGES)))
    snap = fx.snapshot()
    offers, failed, notfound = scraper.ingest(query, pages, keys, snap)
    need = sorted({o["url"] for o in offers if o["key"] == "torob" and "seller list not read" in (o.get("why") or "")})
    if b.get("dry"):   # evaluation only (the dashboard uses it to decide which markets deserve another search URL)
        return jsonify(ok=True, token=tok, failed_markets=failed, not_found=notfound, offers=len(offers), need_pages=need)
    return respond(pid, mi, query, keys, offers, failed, notfound, snap)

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
    snap = fx.snapshot()
    offers, failed, notfound = scraper.scrape_all(query, keys, snap)
    return respond(pid, mi, query, keys, offers, failed, notfound, snap)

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
threading.Thread(target=lambda: fx.snapshot(), daemon=True).start()   # warm the exchange-rate cache
# ---- live refresh: re-reads every market that needs no browser tab (JSON APIs + plain HTTP), merges with the last run's other markets ----
LIVE_SEC = int(os.environ.get("PM_LIVE_SEC", 120))
LIVE_KEYS = [m["key"] for m in MARKETS if m.get("api") or not m["render"]]

def live_refresh(pid, mi, query):
    rid = _latest(pid, mi)
    if not rid:
        return
    snap = fx.snapshot()
    new, _, _ = scraper.run_markets([BY_KEY[k] for k in LIVE_KEYS], query, lambda m: scraper.scrape_market(m, query, snap))
    if not new:
        return
    new = scraper.fix_units(new, snap)
    new = [o for o in new if "seller list not read" not in (o.get("why") or "")]   # never replace real seller names with a placeholder
    if not new:
        return
    got = {o["key"] for o in new}
    old = [o for o in db.run_offers(rid) if o["key"] not in got and o["key"] != "manual"]
    all_o = learn(pid, old + new) + manual_offers(pid, mi, snap)
    nrid, _ = db.save_run(pid, mi, query, [m["key"] for m in MARKETS], all_o, [])
    try:
        body = db.run_offers(nrid)
        a = analytics.analyze(pid, mi, body)
        title = next((p["title"] for p in db.products() if p["id"] == pid), "")[:40]
        analytics.events_for(pid, mi, db.run_offers(rid), body, a, title)
    except Exception:
        pass

def live_loop():
    import time
    time.sleep(30)
    while True:
        try:
            for p in db.products8():
                fa = (p.get("title_fa") or "").strip()
                for mi, m in enumerate(p.get("models") or ["Default"]):
                    if not _latest(p["id"], mi):
                        continue   # only products already analysed once
                    q = (p["title"] + ("" if m == "Default" else " " + m)).strip()
                    if fa:
                        q += " | " + fa + ("" if m == "Default" else " " + m)
                    try:
                        live_refresh(p["id"], mi, q)
                    except Exception:
                        pass
        except Exception:
            pass
        time.sleep(LIVE_SEC)

if __name__ == "__main__":
    fx.ensure_poller()
    if LIVE_SEC > 0:
        threading.Thread(target=live_loop, daemon=True).start()
    app.run("127.0.0.1", int(os.environ.get("PM_PORT", 8787)), threaded=True)

def _latest(pid, mi):
    with db.conn() as c:
        r = c.execute("SELECT id FROM runs WHERE product_id=? AND model_idx=? ORDER BY ts DESC LIMIT 1", (pid, mi)).fetchone()
    return r["id"] if r else None

@app.get("/api/analysis")
def analysis():
    pid, mi = request.args.get("product_id"), int(request.args.get("model_idx", 0))
    rid = _latest(pid, mi)
    if not rid:
        return err(404, "not_found", "No run yet")
    offs = learn(pid, [o for o in db.run_offers(rid) if o["key"] != "manual"]) + manual_offers(pid, mi, fx.snapshot())
    for o in offs:
        o.setdefault("updated_ts", o.get("src_ts"))
        o.setdefault("updated_kind", "first_seen")
        o["region"] = (BY_KEY.get(o["key"]) or {"region": "MAN"})["region"]
    return jsonify(analysis=analytics.analyze(pid, mi, offs), offers=offs)

@app.post("/api/price_label")
def price_label():
    b = request.get_json(silent=True) or {}
    if b.get("label") not in ("normal", "abnormal", "clear") or not b.get("product_id") or not b.get("key"):
        return err(400, "bad_request", "product_id, key and label (normal|abnormal|clear) are required")
    try:
        pr = float(b.get("price") or 0)
    except (TypeError, ValueError):
        return err(400, "bad_request", "price must be a number")
    db.add_label(b["product_id"], int(b.get("model_idx") or 0), b["key"], b.get("url") or "", pr, b["label"], b.get("flagged"))
    if b["label"] == "clear":
        with db.conn() as c: c.execute("DELETE FROM labels WHERE product_id=? AND key=? AND label='clear'", (b["product_id"], b["key"]))
    return jsonify(ok=True)

@app.get("/api/freshness")
def get_fresh():
    return jsonify(db.get_setting("freshness") or {"default_h": 24, "markets": {}})

@app.post("/api/freshness")
def set_fresh():
    b = request.get_json(silent=True) or {}
    cfg = db.get_setting("freshness") or {"default_h": 24, "markets": {}}
    try:
        h = float(b["hours"]) if b.get("hours") not in (None, "") else None
    except ValueError:
        return err(400, "bad_request", "hours must be a number")
    if h is not None and h <= 0:
        return err(400, "bad_request", "hours must be > 0")
    if b.get("key"):
        (cfg["markets"].pop(b["key"], None) if h is None else cfg["markets"].__setitem__(b["key"], h))
    elif h:
        cfg["default_h"] = h
    db.set_setting("freshness", cfg)
    return jsonify(ok=True, **cfg)

@app.get("/api/events")
def get_events():
    return jsonify(db.events(request.args.get("product_id"), int(request.args.get("limit", 40))))

@app.post("/api/events/seen")
def events_seen():
    db.mark_seen()
    return jsonify(ok=True)

@app.post("/api/decision")
def decision():
    b = request.get_json(silent=True) or {}
    if b.get("action") not in ("approve", "reject", "override") or not b.get("product_id"):
        return err(400, "bad_request", "product_id and action (approve|reject|override) are required")
    db.add_decision(b["product_id"], int(b.get("model_idx") or 0), b.get("suggested"), b.get("price"), b["action"], b.get("note"))
    if b["action"] in ("approve", "override") and b.get("price"):   # an approved price becomes the new "current price" for the change-cap guardrail
        p = next((x for x in db.products8() if x["id"] == b["product_id"]), None)
        if p: p["price"] = b["price"]; db.upsert_product8(p)
    return jsonify(ok=True)

@app.post("/api/manual_offer")
def manual_add():
    b = request.get_json(silent=True) or {}
    try:
        price = float(b["price"]) / 1e6
    except (KeyError, TypeError, ValueError):
        return err(400, "bad_request", "price (Toman) is required")
    if price <= 0 or not b.get("product_id"):
        return err(400, "bad_request", "product_id and a positive price are required")
    return jsonify(id=db.add_manual(b["product_id"], int(b.get("model_idx") or 0), b.get("marketplace") or "Manual", b.get("seller") or "", price, b.get("url") or ""))

@app.delete("/api/manual_offer/<int:mid>")
def manual_del(mid):
    db.del_manual(mid)
    return jsonify(ok=True)
