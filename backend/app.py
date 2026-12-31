"""PriceMind backend. Run: python app.py  (http://127.0.0.1:8787)"""
import hashlib, json, math, os, threading, time, uuid
from flask import Flask, jsonify, request
import db, fx, scraper, analytics
import snapshots as SN
import audit_api
from markets import MARKETS, BY_KEY

app = Flask(__name__)
TTL = int(os.environ.get("PM_CACHE_TTL", 900))

@app.after_request
def cors(r):
    r.headers["Access-Control-Allow-Origin"] = "*"
    r.headers["Access-Control-Allow-Headers"] = "Content-Type"
    r.headers["Access-Control-Allow-Methods"] = "GET,POST,PUT,DELETE,OPTIONS"
    return r

@app.route("/api/<path:_>", methods=["OPTIONS"])
def opts(_):
    return ("", 204)

def err(status, code, msg, **extra):
    return jsonify(error=code, message=msg, **extra), status

def _safe_int(val, default=0, lo=None, hi=None):
    if val in (None, ""):
        return default
    try:
        n = int(val)
    except (TypeError, ValueError):
        return None
    if (lo is not None and n < lo) or (hi is not None and n > hi):
        return None
    return n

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
    with db.conn() as c: c.execute("DELETE FROM snapshots WHERE product_id=?", (pid,))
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

_PL = {}
def _plock(pid, mi):
    with SN._L:
        return _PL.setdefault((pid, int(mi)), threading.RLock())

def _osig(offs):
    return sorted((o["key"], o["url"], round(o["price"], 6), o["match"]) for o in offs)

def inputs_sig(pid, mi):
    """Everything (besides the offers) the analysis depends on: when none of it changed, the stored analysis is reused as-is."""
    with db.conn() as c:
        p = c.execute("SELECT title,title_fa,models,cost,price,min_margin,max_change,fx_linked,cost_ref FROM products WHERE id=?", (pid,)).fetchone()
        a = [tuple(c.execute("SELECT COUNT(*),COALESCE(MAX(ts),0),COALESCE(MAX(id),0) FROM %s WHERE product_id=?" % t, (pid,)).fetchone())
             for t in ("labels", "verdicts", "manual_offers", "decisions")]
    try: u = round(fx.snapshot()["usd_toman"] / 100)
    except Exception: u = 0
    raw = json.dumps([list(p) if p else None, a, db.get_setting("freshness"), db.get_setting("anom_k"), u, int(time.time() // SN.BUCKET)], default=str)
    return hashlib.sha1(raw.encode()).hexdigest()[:16]

def compute(pid, mi, base):
    """Offers (as stored) -> (analysis, offers with manual entries, regions and update times)."""
    snap = fx.snapshot()
    offs = learn(pid, [dict(o) for o in base if o["key"] != "manual"])
    for o in offs:
        o.pop("anomaly", None); o.pop("anomaly_reason", None)
    offs += manual_offers(pid, mi, snap)
    for o in offs:
        o.setdefault("updated_ts", o.get("src_ts")); o.setdefault("updated_kind", "first_seen")
        o["region"] = (BY_KEY.get(o["key"]) or {"region": "MAN"})["region"]
    return analytics.analyze(pid, mi, offs), offs

def make_body(pid, mi, query, rid, ts, base, failed, notfound, events_prev=None):
    an, offs = compute(pid, mi, base)
    body = dict(product_id=pid, model_idx=mi, query=query, run_id=rid, scraped_at=ts, cached=False, offers=offs, failed_markets=failed,
                not_found=notfound, fx=fx.public(fx.snapshot()), history=db.history(pid, mi), analysis=an)
    if events_prev is not None:
        try:
            title = (next((p["title"] for p in db.products() if p["id"] == pid), "") or "")[:40]
            analytics.events_for(pid, mi, events_prev, offs, an, title)
        except Exception as e:   # analytics must never break the stored result
            body["analysis_error"] = str(e)
    return body

def _publish(pid, mi, query, rid, ts, base, failed, notfound, changed, targets, now, live, prev_off):
    """Write the snapshot row of each target market-config (independent per config)."""
    sig, out = inputs_sig(pid, mi), None
    for cfg, keys in targets:
        sub = [o for o in base if o["key"] in keys or o["key"] == "manual"]
        sf = [f for f in failed if f["key"] in keys]
        ex = SN.get(pid, mi, cfg)
        if ex and ex["data"] and not changed and ex["sig"] == sig and ex["run_id"] == rid:
            body = ex["data"]; body["scraped_at"] = now
            SN.touch(pid, mi, cfg, now, sig, body, live=live)
        else:
            body = make_body(pid, mi, query, rid, ts, sub, sf, notfound, prev_off if changed else None)
            SN.put(pid, mi, cfg, keys, query, rid, ts, (ex or {}).get("fetched_ts") if live else now, sig, body,
                   partial=bool(sf), live_ts=now if live else (ex or {}).get("live_ts"))
        out = out or (body, cfg)
    return out

def commit(pid, mi, query, cfg_in, offers, failed, notfound, carry=True, live=False, targets=None):
    """Single write path for fresh market data. Never replaces good data with a failure; never stores an identical run twice.
    -> (status, body_or_message, cfg) with status in ok | kept"""
    cfg, keys = SN.norm_cfg(cfg_in, BY_KEY)
    targets = targets or [(cfg, keys)]
    with _plock(pid, mi):
        now, snap = time.time(), fx.snapshot()
        pr = db.latest_run(pid, mi)
        prev_off = db.run_offers(pr["id"]) if pr else []
        real_prev = [o for o in prev_off if o["key"] != "manual"]
        if not offers and (failed or real_prev):   # nothing new could be read: keep what we have, only note the failure
            msg = ", ".join(f["market"] for f in failed) or "no offers found"
            for c_, k_ in targets: SN.fail(pid, mi, c_, k_, query, "refresh failed (" + msg + "); showing last good data")
            return "kept", msg, cfg
        base = learn(pid, offers) + manual_offers(pid, mi, snap)
        if carry and failed and prev_off:   # a market that failed keeps its last good offers instead of vanishing
            got = {o["key"] for o in base}
            base += [o for o in prev_off if o["key"] in ({f["key"] for f in failed} - got) and o["key"] != "manual"]
        unchanged = bool(pr and _osig(base) == _osig(prev_off) and
                         {f["key"] for f in failed} == {f["key"] for f in json.loads(pr["failed"] or "[]")})
        if unchanged:
            rid, ts = pr["id"], pr["ts"]; db.touch_state([o["url"] for o in base], now)
        else:
            rid, ts = db.save_run(pid, mi, query, keys, base, failed)
        body, c0 = _publish(pid, mi, query, rid, ts if not unchanged else pr["ts"], db.run_offers(rid), failed, notfound, not unchanged, targets, now, live, prev_off)
        return "ok", body, c0

def respond(pid, mi, query, keys, offers, failed, notfound, snap, cfg=None):
    st, body, cfg_id = commit(pid, mi, query, cfg or keys, offers, failed, notfound)
    if st == "kept":
        s = SN.get(pid, mi, cfg_id)
        return err(502, "extraction_failed", "Could not refresh from: " + body + " (previous data kept)", failed_markets=failed, not_found=notfound,
                   **({k: v for k, v in s["data"].items() if k not in ("failed_markets", "not_found")} if s and s["data"] else {}))
    body = dict(body, cfg=cfg_id)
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
        if v is not None and (not math.isfinite(v) or not 10_000 <= v <= 2_000_000):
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
    days = _safe_int(request.args.get("days"), 30, 1, 400)
    if days is None: return err(400, "bad_request", "days must be an integer between 1 and 400")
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
_PAGES_LOCK = threading.Lock()

@app.post("/api/ingest")
def ingest():
    """The dashboard loads each market page in the user's own browser and posts the HTML here."""
    b = request.get_json(silent=True) or {}
    r = resolve(b)
    if not isinstance(r, tuple) or len(r) != 4:
        return r
    pid, mi, query, keys = r
    tok = b.get("token") or uuid.uuid4().hex
    with _PAGES_LOCK:
        pages = PAGES.pop(tok, []) + [x for x in (b.get("pages") or []) if isinstance(x, dict)]
        PAGES[tok] = pages
        while len(PAGES) > 4:
            PAGES.pop(next(iter(PAGES)))
    snap = fx.snapshot()
    offers, failed, notfound = scraper.ingest(query, pages, keys, snap)
    need = sorted({o["url"] for o in offers if o["key"] == "torob" and "seller list not read" in (o.get("why") or "")})
    if b.get("dry"):   # evaluation only (the dashboard uses it to decide which markets deserve another search URL)
        return jsonify(ok=True, token=tok, failed_markets=failed, not_found=notfound, offers=len(offers), need_pages=need)
    return respond(pid, mi, query, keys, offers, failed, notfound, snap, b.get("cfg"))

@app.post("/api/scrape")
def scrape():
    b = request.get_json(silent=True) or {}
    r = resolve(b)
    if not isinstance(r, tuple) or len(r) != 4:
        return r
    pid, mi, query, keys = r
    cfg, ks = SN.norm_cfg(b.get("cfg") or keys, BY_KEY)
    if not b.get("refresh"):   # snapshot first: no scraper runs while a fresh one exists
        s = SN.get(pid, mi, cfg)
        if s and s["data"] and not SN.meta(s)["stale"]:
            return jsonify(ok=True, **dict(s["data"], cached=True, cfg=cfg))
    ok, job = SN.claim(pid, mi, "scrape")
    if not ok:   # same product+model already being scraped: wait for that run instead of starting another
        for _ in range(240):
            time.sleep(1)
            if not SN.updating(pid, mi): break
        s = SN.get(pid, mi, cfg)
        if s and s["data"]: return jsonify(ok=True, **dict(s["data"], cached=True, cfg=cfg))
        return err(409, "busy", "A scrape for this product is already running")
    try:
        snap = fx.snapshot()
        offers, failed, notfound = scraper.scrape_all(query, ks, snap)
        return respond(pid, mi, query, ks, offers, failed, notfound, snap, ks)
    finally:
        SN.release(pid, mi, job["id"])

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

db.init(); SN.init()
audit_api.register(app, compute)
threading.Thread(target=lambda: fx.snapshot(), daemon=True).start()   # warm the exchange-rate cache

def _latest(pid, mi):
    r = db.latest_run(pid, mi)
    return r["id"] if r else None

def _nq(q): return " ".join((q or "").lower().split())
def expected_query(prod, mi):
    models = prod.get("models") or ["Default"]; m = models[mi] if mi < len(models) else "Default"; fa = (prod.get("title_fa") or "").strip()
    q = (prod["title"] + ("" if m == "Default" else " " + m)).strip()
    return q + (" | " + fa + ("" if m == "Default" else " " + m) if fa else "")

def snapshot_for(pid, mi, cfg_in):
    """Stored snapshot for (product, model, market-config): instant, never scrapes. Re-derives the analysis only when its inputs changed.
    Falls back to the latest stored run (so data saved before snapshots existed shows up immediately)."""
    cfg, keys = SN.norm_cfg(cfg_in, BY_KEY)
    with _plock(pid, mi):
        s = SN.get(pid, mi, cfg)
        prod = next((p for p in db.products8() if p["id"] == pid), None)
        if s and s["data"] and prod and _nq(s["query"]) != _nq(expected_query(prod, mi)):   # product renamed / variants changed: old data answers another query
            with db.conn() as c_: c_.execute("DELETE FROM snapshots WHERE product_id=? AND model_idx=?", (pid, mi))
            s = None
        if not (s and s["data"]):
            pr = db.latest_run(pid, mi)
            if not pr or not set(keys) <= set(json.loads(pr["markets"] or "[]")):
                return None, cfg, s
            if not prod: return None, cfg, s
            base = [o for o in db.run_offers(pr["id"]) if o["key"] in keys or o["key"] == "manual"]
            fk = [f for f in json.loads(pr["failed"] or "[]") if f.get("key") in keys]
            with db.conn() as c_: q = (c_.execute("SELECT query FROM runs WHERE id=?", (pr["id"],)).fetchone() or [""])[0]
            if _nq(q) != _nq(expected_query(prod, mi)): return None, cfg, s
            body = make_body(pid, mi, q, pr["id"], pr["ts"], base, fk, [])
            SN.put(pid, mi, cfg, keys, q, pr["id"], pr["ts"], pr["ts"], inputs_sig(pid, mi), body, partial=bool(fk))
            return SN.get(pid, mi, cfg), cfg, None
        sig = inputs_sig(pid, mi)
        if s["sig"] != sig:   # product economics / labels / verdicts / freshness settings (or time bucket) changed: cheap re-derivation, no scraping
            an, offs = compute(pid, mi, s["data"]["offers"])
            s["data"].update(analysis=an, offers=offs, fx=fx.public(fx.snapshot()), history=db.history(pid, mi))
            SN.touch(pid, mi, cfg, s["fetched_ts"], sig, s["data"]); s["sig"] = sig
        return s, cfg, None

@app.get("/api/snapshot")
def get_snapshot():
    pid, mi = request.args.get("product_id"), int(request.args.get("model_idx", 0))
    s, cfg, bad = snapshot_for(pid, mi, request.args.get("cfg"))
    if not s:
        return err(404, "no_snapshot", "No stored snapshot yet", cfg=cfg, meta=SN.meta(bad) if bad else None)
    body = dict(s["data"], cached=True, cfg=cfg)
    return jsonify(ok=True, meta=SN.meta(s), **body)

@app.get("/api/snapshots")
def list_snapshots():
    return jsonify(snapshots=SN.all_meta(), policy=SN.policy(), jobs=[dict(product_id=k[0], model_idx=k[1], kind=j["kind"]) for k, j in list(SN.JOBS.items()) if SN.updating(*k)])

@app.post("/api/refresh/claim")
def refresh_claim():
    b = request.get_json(silent=True) or {}
    pid, mi = b.get("product_id"), int(b.get("model_idx") or 0)
    if not pid: return err(400, "bad_request", "product_id is required")
    ok, j = SN.claim(pid, mi, "client", lease=int(b.get("lease") or 240))
    return jsonify(ok=True, granted=ok, job=j["id"] if ok else None, running=None if ok else j["kind"])

@app.post("/api/refresh/release")
def refresh_release():
    b = request.get_json(silent=True) or {}
    SN.release(b.get("product_id"), int(b.get("model_idx") or 0), b.get("job"))
    err_msg = b.get("error")
    if err_msg and b.get("product_id"):   # a failed client refresh: record it, keep the last good snapshot
        cfg, keys = SN.norm_cfg(b.get("cfg"), BY_KEY)
        SN.fail(b["product_id"], int(b.get("model_idx") or 0), cfg, keys, b.get("query") or "", str(err_msg))
    return jsonify(ok=True)

@app.get("/api/refresh_policy")
def get_policy():
    return jsonify(SN.policy())

@app.post("/api/refresh_policy")
def set_policy():
    try:
        return jsonify(ok=True, **SN.set_policy(request.get_json(silent=True) or {}))
    except (ValueError, TypeError) as e:
        return err(400, "bad_request", str(e))

@app.get("/api/analysis")
def analysis():
    pid, mi = request.args.get("product_id"), int(request.args.get("model_idx", 0))
    cfg = request.args.get("cfg")
    s, _, _ = snapshot_for(pid, mi, cfg)
    if not s:   # legacy callers without a matching config: use the latest stored run
        rid = _latest(pid, mi)
        if not rid:
            return err(404, "not_found", "No run yet")
        an, offs = compute(pid, mi, db.run_offers(rid))
        return jsonify(analysis=an, offers=offs)
    return jsonify(analysis=s["data"]["analysis"], offers=s["data"]["offers"])

# ---- live refresh: re-reads the markets that need no browser tab (JSON APIs + plain HTTP) on their own per-source interval ----
LIVE_MARKETS = [m for m in MARKETS if m.get("api") or not m["render"]]
LAST = {}   # (market, pid, mi) -> last attempt (also gated by the persisted snapshot times, so a backend restart never triggers a rescrape wave)

def _persisted_ts(pid, mi):
    return max([max(r.get("fetched_ts") or 0, r.get("live_ts") or 0) for r in SN.rows(pid, mi)] or [0])

def live_refresh(pid, mi, query):
    pr = db.latest_run(pid, mi)
    if not pr or SN.updating(pid, mi):
        return
    pol, now = SN.policy(), time.time()
    p0 = _persisted_ts(pid, mi)
    due = [m for m in LIVE_MARKETS if now - max(LAST.get((m["key"], pid, mi), 0), p0) >= SN.interval(m, pol)]
    if not due:
        return
    ok, job = SN.claim(pid, mi, "live", lease=180)
    if not ok:
        return
    try:
        for m in due: LAST[(m["key"], pid, mi)] = now
        snap = fx.snapshot()
        new, _, _ = scraper.run_markets(due, query, lambda m: scraper.scrape_market(m, query, snap))
        if not new:
            return
        new = [o for o in scraper.fix_units(new, snap) if "seller list not read" not in (o.get("why") or "")]   # never replace real seller names with a placeholder
        if not new:
            return
        got = {o["key"] for o in new}
        old = [o for o in db.run_offers(pr["id"]) if o["key"] not in got and o["key"] != "manual"]
        rows_ = SN.rows(pid, mi)
        tg = [(r["cfg"], r["keys"]) for r in rows_ if r["data"]] or [SN.norm_cfg(None, BY_KEY)]
        commit(pid, mi, query, None, old + new, [], [], carry=False, live=True, targets=tg)
    finally:
        SN.release(pid, mi, job["id"])

def live_loop():
    time.sleep(30)
    while True:
        pol = SN.policy()
        try:
            for p in (db.products8() if pol["live_sec"] > 0 else []):
                fa = (p.get("title_fa") or "").strip()
                for mi, m in enumerate(p.get("models") or ["Default"]):
                    if not _latest(p["id"], mi):
                        continue   # only products already analysed once
                    q = (p["title"] + ("" if m == "Default" else " " + m)).strip()
                    if fa:
                        q += " | " + fa + ("" if m == "Default" else " " + m)
                    SN.enqueue((p["id"], mi), lambda pid=p["id"], mi=mi, q=q: live_refresh(pid, mi, q))   # bounded parallel queue, de-duplicated
        except Exception:
            pass
        time.sleep(20 if pol["live_sec"] > 0 else 60)   # cadence of the check; each source is gated by its own interval

def start_background():
    fx.ensure_poller()
    threading.Thread(target=live_loop, daemon=True).start()
    audit_api.start_scheduler()

@app.post("/api/price_label")
def price_label():
    b = request.get_json(silent=True) or {}
    if b.get("label") not in ("normal", "abnormal", "clear") or not b.get("product_id") or not b.get("key"):
        return err(400, "bad_request", "product_id, key and label (normal|abnormal|clear) are required")
    try:
        pr = float(b.get("price") or 0)
    except (TypeError, ValueError):
        return err(400, "bad_request", "price must be a number")
    if not math.isfinite(pr):
        return err(400, "bad_request", "price must be a finite number")
    mi = _safe_int(b.get("model_idx"), 0, 0)
    if mi is None:
        return err(400, "bad_request", "model_idx must be a non-negative integer")
    db.add_label(b["product_id"], mi, b["key"], b.get("url") or "", pr, b["label"], b.get("flagged"))
    return jsonify(ok=True, label=b["label"])

@app.get("/api/freshness")
def get_fresh():
    return jsonify(db.get_setting("freshness") or {"default_h": 24, "markets": {}})

@app.post("/api/freshness")
def set_fresh():
    b = request.get_json(silent=True) or {}
    cfg = db.get_setting("freshness") or {"default_h": 24, "markets": {}}
    try:
        h = float(b["hours"]) if b.get("hours") not in (None, "") else None
    except (TypeError, ValueError):
        return err(400, "bad_request", "hours must be a number")
    if h is not None and (not math.isfinite(h) or h <= 0):
        return err(400, "bad_request", "hours must be > 0")
    if b.get("key"):
        (cfg["markets"].pop(b["key"], None) if h is None else cfg["markets"].__setitem__(b["key"], h))
    elif h:
        cfg["default_h"] = h
    db.set_setting("freshness", cfg)
    return jsonify(ok=True, **cfg)

@app.get("/api/events")
def get_events():
    lim = _safe_int(request.args.get("limit"), 40, 1, 200)
    if lim is None: return err(400, "bad_request", "limit must be an integer between 1 and 200")
    return jsonify(db.events(request.args.get("product_id"), lim))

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
    if not math.isfinite(price) or price <= 0 or not b.get("product_id"):
        return err(400, "bad_request", "product_id and a positive price are required")
    return jsonify(id=db.add_manual(b["product_id"], int(b.get("model_idx") or 0), b.get("marketplace") or "Manual", b.get("seller") or "", price, b.get("url") or ""))

@app.delete("/api/manual_offer/<int:mid>")
def manual_del(mid):
    db.del_manual(mid)
    return jsonify(ok=True)

if __name__ == "__main__":
    fx.ensure_poller()
    threading.Thread(target=live_loop, daemon=True).start()
    audit_api.start_scheduler()
    app.run("127.0.0.1", int(os.environ.get("PM_PORT", 8787)), threaded=True)
