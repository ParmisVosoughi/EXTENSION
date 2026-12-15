"""Persistent per-(product, model, market-config) snapshots + request control (leases, single-flight, bounded bg queue).
Reading a snapshot never touches a scraper: it is a single SQLite row (analysis included) that is re-derived only when its inputs change."""
import hashlib, json, os, threading, time, uuid
from concurrent.futures import ThreadPoolExecutor
import db

_L = threading.RLock()
TTL_DEFAULT = int(os.environ.get("PM_CACHE_TTL", 900))      # snapshot considered stale after this many seconds
BUCKET = int(os.environ.get("PM_ANALYSIS_BUCKET_S", 600))   # time-dependent analysis (freshness ages) is re-derived at most this often

def init():
    with db.conn() as c:   # additive only: nothing existing is touched
        c.executescript("""CREATE TABLE IF NOT EXISTS snapshots(product_id TEXT,model_idx INTEGER,cfg TEXT,keys TEXT,query TEXT,run_id INTEGER,
 data_ts REAL,fetched_ts REAL,live_ts REAL,sig TEXT,data TEXT,status TEXT DEFAULT 'ok',err TEXT,err_ts REAL,partial INTEGER DEFAULT 0,PRIMARY KEY(product_id,model_idx,cfg));
CREATE INDEX IF NOT EXISTS ix_snap_p ON snapshots(product_id,model_idx);""")

# ---------- policy (all values configurable at runtime via /api/refresh_policy) ----------
def policy():
    p = db.get_setting("refresh_policy") or {}
    g = lambda k, d: max(5, int(p.get(k) or d))
    return dict(ttl_s=g("ttl_s", TTL_DEFAULT), live_sec=int(p["live_sec"]) if p.get("live_sec") is not None else int(os.environ.get("PM_LIVE_SEC", 120)),
                api_sec=g("api_sec", 120), http_sec=g("http_sec", 600), poll_sec=g("poll_sec", 30),
                sources={k: int(v) for k, v in (p.get("sources") or {}).items() if str(v).isdigit()})
def set_policy(b):
    p = db.get_setting("refresh_policy") or {}
    for k in ("ttl_s", "live_sec", "api_sec", "http_sec", "poll_sec"):
        if b.get(k) is not None:
            v = int(b[k])
            if (k == "live_sec" and v < 0) or (k != "live_sec" and v < 5):
                raise ValueError(k + " out of range")
            p[k] = v
    if isinstance(b.get("sources"), dict):
        p["sources"] = {k: int(v) for k, v in b["sources"].items() if int(v) >= 5}
    db.set_setting("refresh_policy", p)
    return policy()
def interval(m, pol=None):
    pol = pol or policy()
    return pol["sources"].get(m["key"]) or (pol["api_sec"] if m.get("api") else pol["http_sec"])

# ---------- market config -> stable id ----------
def norm_cfg(cfg, all_keys):
    ks = sorted({k for k in (cfg.split(",") if isinstance(cfg, str) else (cfg or [])) if k in all_keys}) or sorted(all_keys)
    return hashlib.sha1(",".join(ks).encode()).hexdigest()[:12], ks

# ---------- storage ----------
def _row(r):
    d = dict(r); d["keys"] = json.loads(d["keys"] or "[]")
    d["data"] = json.loads(d["data"]) if d.get("data") else None
    return d
def get(pid, mi, cfg):
    with db.conn() as c:
        r = c.execute("SELECT * FROM snapshots WHERE product_id=? AND model_idx=? AND cfg=?", (pid, mi, cfg)).fetchone()
    return _row(r) if r else None
def rows(pid, mi):
    with db.conn() as c:
        return [_row(r) for r in c.execute("SELECT * FROM snapshots WHERE product_id=? AND model_idx=?", (pid, mi))]
def put(pid, mi, cfg, keys, query, run_id, data_ts, fetched_ts, sig, body, partial=False, live_ts=None):
    """Store a valid snapshot (replaces the previous good one only with new valid data)."""
    with _L, db.conn() as c:
        c.execute("""INSERT INTO snapshots(product_id,model_idx,cfg,keys,query,run_id,data_ts,fetched_ts,live_ts,sig,data,status,err,err_ts,partial) VALUES(?,?,?,?,?,?,?,?,?,?,?,'ok',NULL,NULL,?)
 ON CONFLICT(product_id,model_idx,cfg) DO UPDATE SET keys=excluded.keys,query=excluded.query,run_id=excluded.run_id,data_ts=excluded.data_ts,fetched_ts=excluded.fetched_ts,live_ts=excluded.live_ts,
 sig=excluded.sig,data=excluded.data,status='ok',err=NULL,err_ts=NULL,partial=excluded.partial""",
                  (pid, mi, cfg, json.dumps(keys), query, run_id, data_ts, fetched_ts, live_ts, sig, json.dumps(body, ensure_ascii=False), int(bool(partial))))
def touch(pid, mi, cfg, ts, sig=None, body=None, live=False):
    """Re-fetched, nothing changed: only the fetch time moves (no duplicate rows, no re-analysis)."""
    col = "live_ts" if live else "fetched_ts"
    with _L, db.conn() as c:
        if body is None:
            c.execute("UPDATE snapshots SET %s=?,status='ok',err=NULL,err_ts=NULL WHERE product_id=? AND model_idx=? AND cfg=?" % col, (ts, pid, mi, cfg))
        else:
            c.execute("UPDATE snapshots SET %s=?,sig=?,data=?,status='ok',err=NULL,err_ts=NULL WHERE product_id=? AND model_idx=? AND cfg=?" % col,
                      (ts, sig, json.dumps(body, ensure_ascii=False), pid, mi, cfg))
def fail(pid, mi, cfg, keys, query, msg):
    """A failed refresh only records the error; the last good data stays untouched."""
    with _L, db.conn() as c:
        c.execute("""INSERT INTO snapshots(product_id,model_idx,cfg,keys,query,status,err,err_ts) VALUES(?,?,?,?,?,'error',?,?)
 ON CONFLICT(product_id,model_idx,cfg) DO UPDATE SET status='error',err=excluded.err,err_ts=excluded.err_ts""",
                  (pid, mi, cfg, json.dumps(keys), query, (msg or "")[:300], time.time()))
def meta(r, ttl=None):
    ttl = ttl or policy()["ttl_s"]; now = time.time(); f = r.get("fetched_ts")
    return dict(product_id=r["product_id"], model_idx=r["model_idx"], cfg=r["cfg"], has_data=bool(r.get("sig")), fetched_ts=f, live_ts=r.get("live_ts"),
                last_ts=max(f or 0, r.get("live_ts") or 0) or None, data_ts=r.get("data_ts"),
                age_s=(now - f) if f else None, stale=(not f) or now - f > ttl, ttl_s=ttl, status=r.get("status") or "ok", error=r.get("err"), error_ts=r.get("err_ts"),
                partial=bool(r.get("partial")), updating=updating(r["product_id"], r["model_idx"]))
def all_meta():
    with db.conn() as c:
        rs = [dict(r) for r in c.execute("SELECT product_id,model_idx,cfg,fetched_ts,live_ts,data_ts,status,err,err_ts,partial,sig FROM snapshots")]
    ttl = policy()["ttl_s"]
    return [meta(r, ttl) for r in rs]

# ---------- leases: exactly one scrape per (product, model) at a time, across every dashboard instance ----------
JOBS = {}
def claim(pid, mi, kind="client", lease=240):
    k, now = (pid, int(mi)), time.time()
    with _L:
        j = JOBS.get(k)
        if j and now - j["ts"] < j["lease"]:
            return False, j
        JOBS[k] = j = dict(id=uuid.uuid4().hex[:12], ts=now, kind=kind, lease=lease)
        return True, j
def renew(pid, mi, jid):
    with _L:
        j = JOBS.get((pid, int(mi)))
        if j and j["id"] == jid: j["ts"] = time.time(); return True
    return False
def release(pid, mi, jid=None):
    with _L:
        j = JOBS.get((pid, int(mi)))
        if j and (jid is None or j["id"] == jid): del JOBS[(pid, int(mi))]
def updating(pid, mi):
    j = JOBS.get((pid, int(mi)))
    return bool(j and time.time() - j["ts"] < j["lease"])

# ---------- bounded background queue with de-duplication ----------
_EX = ThreadPoolExecutor(max_workers=int(os.environ.get("PM_BG_WORKERS", 2)), thread_name_prefix="pm-bg")
_Q = set()
def enqueue(key, fn):
    with _L:
        if key in _Q: return False
        _Q.add(key)
    def run():
        try: fn()
        except Exception: pass
        finally:
            with _L: _Q.discard(key)
    _EX.submit(run); return True
