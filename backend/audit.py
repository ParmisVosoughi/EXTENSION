"""Data Audit engine: validation rules, quality dimensions, scoring, issues, duplicates, profiling, sources, lineage, impact.
Reads the existing tables only; writes only audit_* tables (and verdicts, through the existing db.add_verdict, on an explicit manager decision).
Never scrapes. Unavailable values are None."""
import hashlib, json, math, re, sqlite3, statistics as st, threading, time
from collections import Counter, defaultdict
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
import db, analytics, scraper, fx
from markets import MARKETS, BY_KEY

COMPUTE = None   # app.compute: the same (offers -> verdicts, manual offers, anomalies) path the pricing analysis uses
FORMULA_VERSION = "pm-dq-1.0"
WEIGHTS = dict(completeness=15, validity=12, accuracy=10, consistency=12, uniqueness=10, freshness=15, credibility=8, relevance=10, traceability=4, representativeness=4)
SEVERITIES = ("Critical", "High", "Medium", "Low", "Informational")
STATUSES = ("New", "Investigating", "Confirmed", "False Positive", "Resolved", "Ignored", "Reopened")
CLOSED = ("False Positive", "Resolved", "Ignored")
DECISIONS = ("same_listing", "keep_separate", "confirm_match", "reject_match", "manual_review", "undo")

# id -> (description, dimension, fields, severity, default params)
RULES = {
 "PRICE_POSITIVE": ("Price must be a finite number above zero", "validity", ["price"], "Critical", {}),
 "VALID_CURRENCY": ("Currency must be a known code", "validity", ["currency"], "High", {}),
 "VALID_URL": ("Listing URL must be http(s) with a host", "validity", ["url"], "Medium", {}),
 "TITLE_REQUIRED": ("Title must be present", "completeness", ["title"], "High", {"min_length": 3}),
 "SELLER_REQUIRED": ("A real seller name must be present", "completeness", ["seller"], "Low", {}),
 "TIMESTAMP_VALID": ("Timestamps must be plausible and ordered", "validity", ["ts", "src_ts"], "Medium", {"future_tolerance_h": 24}),
 "PRODUCT_MATCH": ("Title must match the searched product", "relevance", ["title"], "High", {}),
 "VARIANT_MATCH": ("Storage and variant words must agree; no accessories", "relevance", ["title"], "High", {}),
 "CURRENCY_UNIT": ("Normalized price must agree with the original price and unit", "consistency", ["price", "price_orig", "currency"], "High", {"tolerance_pct": 2, "min_toman": 1000}),
 "MARKET_REGION": ("Currency and URL must agree with the marketplace", "consistency", ["currency", "url"], "Low", {}),
 "UNIQUE_LISTING": ("A listing should appear once", "uniqueness", ["url", "title"], "Medium", {"similarity": 0.9}),
 "FRESHNESS_LIMIT": ("Listing age within the marketplace update interval (empty max_age_h = Freshness settings)", "freshness", ["updated_ts"], "Low", {"max_age_h": None}),
}
PARAM_RANGE = dict(min_length=(1, 100), future_tolerance_h=(0, 720), tolerance_pct=(0, 100), min_toman=(0, 1e9), similarity=(.5, 1), max_age_h=(1, 8760))

SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_runs(id INTEGER PRIMARY KEY AUTOINCREMENT,scope TEXT,scope_hash TEXT,trigger TEXT,status TEXT,created REAL,started REAL,finished REAL,duration REAL,scanned INTEGER,rules INTEGER,issues INTEGER,rule_versions TEXT,summary TEXT,errors TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS ux_audit_active ON audit_runs(scope_hash) WHERE status IN ('Queued','Running');
CREATE TABLE IF NOT EXISTS audit_issues(id INTEGER PRIMARY KEY AUTOINCREMENT,fingerprint TEXT UNIQUE,audit_run_id INTEGER,product_id TEXT,model_idx INTEGER,offer_id INTEGER,run_id INTEGER,marketplace_key TEXT,dimension TEXT,issue_type TEXT,field_name TEXT,severity TEXT,confidence REAL,status TEXT,observed TEXT,expected TEXT,evidence TEXT,occurrences INTEGER,active INTEGER,first_seen REAL,last_seen REAL,updated REAL);
CREATE INDEX IF NOT EXISTS ix_ai_scope ON audit_issues(product_id,model_idx,active,status);
CREATE TABLE IF NOT EXISTS audit_issue_actions(id INTEGER PRIMARY KEY AUTOINCREMENT,issue_id INTEGER,ts REAL,actor TEXT,action TEXT,from_status TEXT,to_status TEXT,comment TEXT,data TEXT);
CREATE INDEX IF NOT EXISTS ix_aia ON audit_issue_actions(issue_id);
CREATE TRIGGER IF NOT EXISTS audit_actions_no_update BEFORE UPDATE ON audit_issue_actions BEGIN SELECT RAISE(ABORT,'history is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_actions_no_delete BEFORE DELETE ON audit_issue_actions BEGIN SELECT RAISE(ABORT,'history is append-only'); END;
CREATE TABLE IF NOT EXISTS audit_rules(rule_id TEXT,version INTEGER,enabled INTEGER,severity TEXT,params TEXT,ts REAL,PRIMARY KEY(rule_id,version))
"""

def _statements(sql):
    buf = ""
    for line in sql.strip().splitlines():
        buf += line + "\n"
        if sqlite3.complete_statement(buf) or line.startswith("CREATE TABLE IF NOT EXISTS audit_rules"):
            yield buf; buf = ""

def init():
    """Backed-up (only when real data exists), additive, transactional, idempotent migration."""
    with db.conn() as c:
        have = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        data = any(c.execute("SELECT 1 FROM %s LIMIT 1" % t).fetchone() for t in ("products", "offers") if t in have)
    if data and "audit_runs" not in have:
        src, dst = db.conn(), sqlite3.connect("%s.bak-%s" % (db.PATH, time.strftime("%Y%m%d-%H%M%S")))
        src.backup(dst); dst.close(); src.close()
    with db._lock:
        c = db.conn()
        try:
            c.execute("BEGIN IMMEDIATE")
            for s in _statements(SCHEMA): c.execute(s)
            c.execute("UPDATE audit_runs SET status='Failed',errors=? WHERE status IN ('Queued','Running')", (json.dumps(["interrupted by a restart"]),))
            c.commit()
        except Exception:
            c.rollback(); raise
        finally:
            c.close()

def q(sql, args=()):
    c = db.conn()
    try: return [dict(r) for r in c.execute(sql, args)]
    finally: c.close()

# ---------------- rules ----------------
def rules():
    saved = {r["rule_id"]: r for r in q("SELECT * FROM audit_rules ORDER BY version")}
    out = {}
    for rid, (desc, dim, fields, sev, params) in RULES.items():
        s = saved.get(rid)
        out[rid] = dict(id=rid, description=desc, dimension=dim, fields=fields, severity=s["severity"] if s else sev,
                        enabled=bool(s["enabled"]) if s else True, params=dict(params, **(json.loads(s["params"]) if s else {})), version=s["version"] if s else 1)
    return out

def save_rule(rid, enabled=None, severity=None, params=None, reset=False):
    cur = rules()[rid]
    d = RULES[rid]
    if reset:
        enabled, severity, params = True, d[3], dict(d[4])
    else:
        if enabled is not None and not isinstance(enabled, bool): raise ValueError("enabled must be true or false")
        if severity is not None and severity not in SEVERITIES: raise ValueError("unknown severity")
        p = dict(cur["params"])
        for k, v in (params or {}).items():
            if k not in d[4]: raise ValueError("unknown parameter " + str(k))
            if v in (None, "") and d[4][k] is None: p[k] = None; continue
            v = float(v); lo, hi = PARAM_RANGE[k]
            if not lo <= v <= hi: raise ValueError("%s must be between %s and %s" % (k, lo, hi))
            p[k] = v
        enabled, severity, params = cur["enabled"] if enabled is None else enabled, severity or cur["severity"], p
    with db._lock, db.conn() as c:
        v = c.execute("SELECT MAX(version) FROM audit_rules WHERE rule_id=?", (rid,)).fetchone()[0]
        if v is None:   # keep the default definition as version 1 in history
            c.execute("INSERT INTO audit_rules VALUES(?,?,?,?,?,?)", (rid, 1, 1, d[3], json.dumps(d[4]), None)); v = 1
        c.execute("INSERT INTO audit_rules VALUES(?,?,?,?,?,?)", (rid, v + 1, int(enabled), severity, json.dumps(params), time.time()))
    _CACHE.clear()
    return rules()[rid]

# ---------------- dataset ----------------
def scope_of(a):
    """Validated filter set (also the identity of an audit run)."""
    s = {}
    for k in ("product_id", "marketplace", "match"):
        if a.get(k) not in (None, "", "All"): s[k] = str(a.get(k))[:100]
    if a.get("model_idx") not in (None, "", "All"): s["model_idx"] = int(a.get("model_idx"))
    days = int(a.get("days") or 30)
    if not 1 <= days <= 3650: raise ValueError("days must be 1..3650")
    s["days"] = days
    for k in ("from", "to"):
        if a.get(k) not in (None, ""): s[k] = float(a.get(k))
    if s.get("marketplace") and s["marketplace"] != "manual" and s["marketplace"] not in BY_KEY: raise ValueError("unknown marketplace")
    if s.get("match") and s["match"] not in ("confirmed", "probable", "unverified", "rejected"): raise ValueError("unknown match status")
    return s

def period(s):
    end = s.get("to") or time.time()
    return s.get("from") or end - s["days"] * 86400, end

def query_for(prod, mi):
    models = prod.get("models") or ["Default"]; m = models[mi] if mi < len(models) else "Default"; fa = (prod.get("title_fa") or "").strip()
    v = "" if m == "Default" else " " + m
    return (prod["title"] + v).strip() + (" | " + fa + v if fa else "")

_CACHE = {}
def _sig():
    with db.conn() as c:
        parts = [tuple(c.execute("SELECT COUNT(*),COALESCE(MAX(rowid),0) FROM %s" % t).fetchone()) for t in ("offers", "runs", "verdicts", "labels", "manual_offers", "products", "audit_issue_actions", "audit_rules")]
        parts.append([tuple(r) for r in c.execute("SELECT * FROM settings")])
    return json.dumps(parts)

def dataset(s):
    """Latest stored run per product/model inside the period (+ manual offers) = the current data set of that scope."""
    lo, hi = period(s)
    prods = {p["id"]: p for p in db.products8()}
    latest = q("""SELECT r.* FROM runs r WHERE r.id=(SELECT r2.id FROM runs r2 WHERE r2.product_id=r.product_id AND r2.model_idx=r.model_idx
                  AND r2.ts>=? AND r2.ts<=? ORDER BY r2.ts DESC,r2.id DESC LIMIT 1)""", (lo, hi))
    latest = [r for r in latest if r["product_id"] in prods and s.get("product_id", r["product_id"]) == r["product_id"] and s.get("model_idx", r["model_idx"]) == r["model_idx"]]
    by = defaultdict(list)
    if latest:
        ids = [r["id"] for r in latest]
        for o in q("""SELECT o.*,s.first_ts,s.changed_ts,s.last_ts FROM offers o LEFT JOIN offer_state s ON s.url=o.url
                      WHERE o.run_id IN (%s) ORDER BY o.id""" % ",".join("?" * len(ids)), ids):
            o["updated_ts"] = o["src_ts"] or o["changed_ts"]
            o["updated_kind"] = "source" if o["src_ts"] else "price_change" if o["changed_ts"] and o["first_ts"] and o["changed_ts"] > o["first_ts"] else "first_seen"
            by[o["run_id"]].append(o)
    groups = []
    for r in latest:
        base = by[r["id"]]
        an, offs = COMPUTE(r["product_id"], r["model_idx"], base)
        ids = {(o["key"], o["url"]): o for o in base}
        for o in offs:
            if o["key"] == "manual":   # manual entries are identified by their manual_offers row
                src = ids.get((o["key"], o["url"]))
                o.update(id=src["id"] if src else None, run_id=r["id"], ts=src["ts"] if src else o.get("src_ts"))
            o["product_id"], o["model_idx"] = r["product_id"], r["model_idx"]
        clean, _ = analytics.eligible(offs)
        ok = {id(o) for o in clean}
        for o in offs: o["eligible"] = id(o) in ok
        groups.append(dict(run=r, product=prods[r["product_id"]], offers=offs, analysis=an,
                           query=r["query"] or query_for(prods[r["product_id"]], r["model_idx"])))
    return groups, prods

def selected(g, s):
    return [o for o in g["offers"] if s.get("marketplace", o["key"]) == o["key"] and s.get("match", o["match"]) == o["match"]]

# ---------------- matching helpers ----------------
TRACK = re.compile(r"^(utm_|ref|gclid|fbclid|spm|source|_trk|tag$|sr$|qid$)", re.I)
def norm_url(u):
    if not u or not u.startswith("http"): return ""
    p = urlsplit(u)
    host = p.netloc.lower()
    return urlunsplit(("https", host[4:] if host.startswith("www.") else host, p.path.rstrip("/"), urlencode(sorted((k, v) for k, v in parse_qsl(p.query) if not TRACK.match(k))), ""))

def listing_id(u):
    m = re.search(r"(dkp-\d+)|/(?:dp|gp/product)/([A-Z0-9]{10})|/itm/(?:[^/]+/)?(\d{8,})|[?&]prk=([\w-]+)|/p/([0-9a-f]{8}-[0-9a-f-]{20,})", u or "")
    return next((x for x in m.groups() if x), None) if m else None

def capacities(title):
    return {t for t in scraper.tokens(title or "") if re.match(r"^\d+(gb|tb)$", t)}

def variants(title):
    return scraper.tokens(title or "") & scraper.VARIANTS

def jaccard(a, b):
    x, y = scraper.tokens(a or ""), scraper.tokens(b or "")
    return len(x & y) / len(x | y) if x and y else 0.0

def seller_known(o):
    s = (o.get("seller") or "").strip()
    return bool(s) and "(seller n/a)" not in s and s != "manual entry"

def duplicate_pairs(offers, sim):
    """Same marketplace + same seller only; differing capacity/variant words are never duplicates."""
    out, bucket = [], defaultdict(list)
    for o in offers:
        bucket[(o["key"], (o.get("seller") or "").strip().lower())].append(o)
    for v in bucket.values():
        for i, a in enumerate(v):
            for b in v[i + 1:]:
                if capacities(a["title"]) != capacities(b["title"]) or variants(a["title"]) != variants(b["title"]): continue
                j = jaccard(a["title"], b["title"]); same_price = abs(a["price"] - b["price"]) < 1e-9
                la, lb = listing_id(a["url"]), listing_id(b["url"])
                how = ("exact_url" if a["url"] and a["url"] == b["url"] else "normalized_url" if norm_url(a["url"]) and norm_url(a["url"]) == norm_url(b["url"])
                       else "listing_id" if la and la == lb else "similar_title_same_price" if same_price and j >= sim else None)
                if how: out.append((a, b, how, j, same_price))
    return out

def identity(o):
    return norm_url(o.get("url")) + "|" + (o.get("seller") or "") if norm_url(o.get("url")) else "%s|%s" % (o.get("seller") or "", o.get("title") or "")

def fingerprint(*parts):
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:20]

# ---------------- evaluation ----------------
def evaluate_offer(o, g, R, now, fresh_cfg, verdicted, labelled, reported):
    """-> {dimension: [(rule_or_field, passed, field, observed, expected, severity)]}. A check that is not applicable is simply absent."""
    res = defaultdict(list)
    m = BY_KEY.get(o["key"]); manual = o["key"] == "manual"
    def chk(dim, name, ok, field, obs=None, exp=None, sev="Medium"):
        res[dim].append((name, bool(ok), field, obs, exp, sev))
    def rule(rid, ok, field, obs=None, exp=None):
        r = R[rid]
        if r["enabled"]: chk(r["dimension"], rid, ok, field, obs, exp, r["severity"])
    p = R["TITLE_REQUIRED"]["params"]
    # completeness (marketplace specific)
    req = dict(price=o.get("price") is not None, currency=o.get("currency"), marketplace=o.get("key"), capture_time=o.get("ts"), product_id=o.get("product_id"))
    if not manual: req["url"] = o.get("url")
    if o["key"] in reported: req["source_time"] = o.get("src_ts")
    for f, v in req.items():
        chk("completeness", "REQUIRED_FIELD", v not in (None, "", False), f, v or None, "a value")
    rule("TITLE_REQUIRED", len((o.get("title") or "").strip()) >= p["min_length"], "title", o.get("title"), "%d+ characters" % p["min_length"])
    if not manual: rule("SELLER_REQUIRED", seller_known(o), "seller", o.get("seller"), "a seller name")
    # validity
    price = o.get("price")
    if price is not None: rule("PRICE_POSITIVE", isinstance(price, (int, float)) and math.isfinite(price) and price > 0, "price", price, "> 0")
    if o.get("currency"): rule("VALID_CURRENCY", o["currency"] in CURRENCIES, "currency", o["currency"], "known currency code")
    if not manual and o.get("url"):
        u = urlsplit(o["url"]); rule("VALID_URL", u.scheme in ("http", "https") and "." in u.netloc, "url", o["url"][:200], "http(s) URL")
    if o.get("ts"):
        tol = now + R["TIMESTAMP_VALID"]["params"]["future_tolerance_h"] * 3600
        times = [t for t in (o.get("ts"), o.get("src_ts"), o.get("first_ts")) if t]
        rule("TIMESTAMP_VALID", all(isinstance(t, (int, float)) and 9e8 < t <= tol for t in times), "ts", times, "between 1998 and now")
    # consistency
    po, cur = o.get("price_orig"), o.get("currency")
    if po is not None and price is not None and cur:
        cp = R["CURRENCY_UNIT"]["params"]; tol = cp["tolerance_pct"] / 100
        exp = po / 1e6 if cur == "IRT" else po / 1e7 if cur == "IRR" else None
        ok = True if exp is None else abs(price - exp) <= abs(exp) * tol + 1e-4
        if o.get("region") in ("IR", "MAN") and 0 < price * 1e6 < cp["min_toman"]: ok, exp = False, None
        rule("CURRENCY_UNIT", ok, "price", "%s %s -> %s million Toman" % (po, cur, price), exp if exp is not None else "at least %d Toman" % cp["min_toman"])
    if m and cur:
        allowed = {"IRT", "IRR"} if m["region"] == "IR" else {m["currency"], "USD"}
        dom = urlsplit(m["search"]).netloc.lower().replace("www.", "").split(".")[-2]
        host = urlsplit(o.get("url") or "").netloc.lower()
        rule("MARKET_REGION", cur in allowed and (not host or dom in host), "currency" if cur not in allowed else "url",
             "%s / %s" % (cur, host or "-"), "%s / *%s*" % ("|".join(sorted(allowed)), dom))
    if not manual and o.get("first_ts") and o.get("last_ts"):
        chk("consistency", "TIME_ORDER", o["first_ts"] <= o["last_ts"] + 1, "last_ts", o["last_ts"], ">= first observed", "Low")
    # relevance
    if not manual and o.get("title"):
        label = scraper.match(g["query"], o["title"], bool(m and m["fa"]))[1]
        rule("PRODUCT_MATCH", bool(label) or o.get("match") == "confirmed" and o["_sig"] in verdicted, "title", o["title"][:160], g["query"])
        want, got = capacities(g["query"]), capacities(o["title"])
        acc = (scraper.tokens(o["title"]) & scraper.ACCESSORY) - scraper.tokens(g["query"])
        rule("VARIANT_MATCH", not acc and not (want and got and not want & got), "title", o["title"][:160], "variant %s, primary product" % (", ".join(sorted(want)) or "as searched"))
    # freshness (same interval settings as the pricing analysis)
    if o.get("updated_ts"):
        lim = R["FRESHNESS_LIMIT"]["params"]["max_age_h"] or (fresh_cfg.get("markets") or {}).get(o["key"], fresh_cfg.get("default_h", 24))
        age = (now - o["updated_ts"]) / 3600
        rule("FRESHNESS_LIMIT", age <= lim, "updated_ts", "%.1f h old (%s)" % (age, o.get("updated_kind")), "<= %s h" % lim)
    # accuracy: only with human evidence
    human = labelled.get((o["key"], o.get("url")))
    if o["_sig"] in verdicted or human:
        chk("accuracy", "HUMAN_VERIFIED", o["match"] != "rejected" and human != "abnormal", "match", human or o["match"], "confirmed / normal", "High")
    chk("credibility", "SOURCE_CREDIBLE", o["match"] in ("confirmed", "probable") and (manual or seller_known(o)) and human != "abnormal",
        "match", "%s, seller %s" % (o["match"], "known" if seller_known(o) else "unknown"), "confirmed/probable with a seller", "Informational")
    for f in ("product_id", "id", "run_id", "key", "price_orig", "price", "ts", "why"):
        chk("traceability", "TRACE_FIELD", o.get(f) not in (None, ""), f, o.get(f), "recorded", "Low")
    return res

CURRENCIES = {m["currency"] for m in MARKETS} | {"USD", "IRT", "IRR"} | set(fx.ORDER)
ISSUE_TYPE = dict(PRICE_POSITIVE="Invalid Price", VALID_CURRENCY="Invalid Currency", VALID_URL="Invalid URL", TITLE_REQUIRED="Missing Title", SELLER_REQUIRED="Missing Seller",
    TIMESTAMP_VALID="Invalid Timestamp", PRODUCT_MATCH="Product Mismatch", VARIANT_MATCH="Variant Mismatch", CURRENCY_UNIT="Currency Unit", UNIQUE_LISTING="Duplicate Listing",
    FRESHNESS_LIMIT="Stale Offer", MARKET_REGION="Market Region", REQUIRED_FIELD="Missing Field", TIME_ORDER="Inconsistent Timestamps")

def evaluate(s, only_rule=None):
    """Pure evaluation of the stored data for a scope -> findings, dimension counters, KPIs."""
    key = (json.dumps(s, sort_keys=True), only_rule, _sig(), int(time.time() // 300))
    if key in _CACHE: return _CACHE[key]
    now, R = time.time(), rules()
    if only_rule: R = {k: dict(v, enabled=v["enabled"] and k == only_rule) for k, v in R.items()}
    groups, prods = dataset(s)
    fresh_cfg = db.get_setting("freshness") or {}
    reported = {r["marketplace_key"] for r in q("SELECT DISTINCT key marketplace_key FROM offers WHERE src_ts IS NOT NULL")}
    false_pos = {r["fingerprint"] for r in q("SELECT fingerprint FROM audit_issues WHERE status='False Positive'")}
    dims = {d: [0, 0] for d in WEIGHTS}; rstat = {r: [0, 0] for r in RULES}
    findings, offers_all, eligible, stale, errors, dups, reps = [], [], 0, 0, [], 0, []
    for g in groups:
        pid, mi = g["run"]["product_id"], g["run"]["model_idx"]
        offs = selected(g, s); offers_all += offs; eligible += sum(o["eligible"] for o in offs)
        ver = {" ".join([v["key"], v["sig"]]) for v in db.verdicts(pid)}
        vurl = {(v["key"], v["url"]) for v in db.verdicts(pid)}
        labelled = {(l["key"], l["url"]): l["label"] for l in db.labels(pid) if l["label"] in ("normal", "abnormal")}
        def add(o, rid, typ, dim, field, obs, exp, sev, conf=1.0, extra=None, ident=None):
            key_ = o["key"] if o else (extra or {}).get("market", "")
            findings.append(dict(fingerprint=fingerprint(pid, mi, key_, rid, field, ident if ident is not None else identity(o)), product_id=pid, model_idx=mi,
                offer_id=o.get("id") if o else None, run_id=g["run"]["id"], marketplace_key=key_, dimension=dim, issue_type=typ, field_name=field, severity=sev, confidence=conf,
                observed=obs, expected=exp, evidence=dict(rule=rid, rule_version=R[rid]["version"] if rid in R else None, query=g["query"], **(extra or {}))))
        for o in offs:
            try:
                sg = " ".join([o["key"], " ".join(sorted(scraper.tokens(o.get("title") or "")))])
                o["_sig"] = sg if sg in ver or (o["key"], o.get("url")) not in vurl else sg + "#u"
                if (o["key"], o.get("url")) in vurl: ver.add(o["_sig"])
                res = evaluate_offer(o, g, R, now, fresh_cfg, ver, labelled, reported)
                for dim, checks in res.items():
                    for name, ok, field, obs, exp, sev in checks:
                        fp_ = fingerprint(pid, mi, o["key"], name, field, identity(o))
                        ok = ok or fp_ in false_pos
                        dims[dim][0] += ok; dims[dim][1] += 1
                        if name in rstat: rstat[name][0 if ok else 1] += 1
                        if not ok and name not in ("HUMAN_VERIFIED", "SOURCE_CREDIBLE", "TRACE_FIELD"):
                            add(o, name, ISSUE_TYPE[name], dim, field, obs, exp, sev)
                if o.get("anomaly") and not only_rule:
                    add(o, "ANOMALY", "Price Anomaly", "consistency", "price", o["price"], (g["analysis"].get("stats") or {}).get("median"),
                        "High" if "unit error" in o.get("anomaly_reason", "") else "Medium", .7, dict(reason=o.get("anomaly_reason"), threshold_k=analytics.anom_k()))
                if o["match"] == "unverified" and not only_rule:
                    add(o, "UNVERIFIED", "Unverified Match", "relevance", "match", "unverified", "confirmed or rejected", "Low", .5, dict(why=o.get("why")))
            except Exception as e:   # one bad record must not stop the audit
                errors.append("offer %s: %s" % (o.get("id"), type(e).__name__))
        r = R["UNIQUE_LISTING"]
        if r["enabled"]:
            extra_dup = set()
            clusters = {}
            for a, b, how, j, same in duplicate_pairs(offs, r["params"]["similarity"]):
                root = clusters.get(id(a)) or dict(members=[a], how=how, sim=j, same=same)
                if not any(x is b for x in root["members"]): root["members"].append(b)
                clusters[id(a)] = clusters[id(b)] = root
                extra_dup.add(id(b))
            seen = set()
            for cl in clusters.values():
                if id(cl) in seen: continue
                seen.add(id(cl)); a = cl["members"][0]
                ident = identity(a)
                if fingerprint(pid, mi, a["key"], "UNIQUE_LISTING", "url", ident) in false_pos:
                    extra_dup -= {id(x) for x in cl["members"]}; continue
                dups += 1
                add(a, "UNIQUE_LISTING", "Duplicate Listing", "uniqueness", "url", "%d records" % len(cl["members"]), "1 record", r["severity"], round(cl["sim"], 2) or .9,
                    dict(method=cl["how"], similarity=round(cl["sim"], 3), same_price=cl["same"], recommendation="Same Listing" if cl["how"] != "similar_title_same_price" else "Manual Review",
                         members=[{k: x.get(k) for k in ("id", "title", "seller", "url", "price", "key", "match", "image")} for x in cl["members"]]), ident)
            n = len(offs); dims["uniqueness"][0] += n - len(extra_dup); dims["uniqueness"][1] += n
            rstat["UNIQUE_LISTING"][0] += n - len(extra_dup); rstat["UNIQUE_LISTING"][1] += len(extra_dup)
        attempted = json.loads(g["run"]["markets"] or "[]")
        if offs and not only_rule:
            got = Counter(o["key"] for o in offs if o["key"] != "manual"); n = sum(got.values())
            if n and attempted and not s.get("marketplace"):
                reg = {BY_KEY[k]["region"] for k in attempted if k in BY_KEY}
                parts = dict(market_coverage=len(set(got) & set(attempted)) / len(attempted), seller_diversity=len({(o["key"], o.get("seller")) for o in offs if o["key"] != "manual"}) / n,
                             independence=min(1.0, (1 - max(got.values()) / n) * 2), geographic=len({BY_KEY[k]["region"] for k in got if k in BY_KEY}) / len(reg) if reg else 0,
                             variant_coverage=len({x["run"]["model_idx"] for x in groups if x["run"]["product_id"] == pid}) / max(1, len(g["product"]["models"])))
                reps.append((sum(parts.values()) / len(parts), n, parts))
        fr = {x["key"]: x for x in g["analysis"].get("freshness", {}).get("markets", [])}
        for k in {o["key"] for o in offs} & set(fr):
            if fr[k]["stale"]: stale += 1
        if not only_rule and not s.get("match"):
            for f in json.loads(g["run"]["failed"] or "[]"):
                k = f.get("key")
                if s.get("marketplace", k) != k: continue
                add(None, "FAILED_MARKET", "Failed Market", "representativeness", "extraction", "%s: %s" % (f.get("kind"), str(f.get("reason"))[:200]), "successful extraction", "Medium",
                    extra=dict(market=k), ident="")
            for sn in q("SELECT data FROM snapshots WHERE product_id=? AND model_idx=? AND run_id=? LIMIT 1", (pid, mi, g["run"]["id"])):
                for f in (json.loads(sn["data"] or "{}").get("not_found") or []):
                    k = f.get("key")
                    if s.get("marketplace", k) != k: continue
                    add(None, "NOT_FOUND", "Not Found", "representativeness", "listing", "source read, product not listed", "-", "Informational", extra=dict(market=k), ident="")
    if reps:
        w = sum(n for _, n, _ in reps)
        dims["representativeness"] = [sum(v * n for v, n, _ in reps) / w * w, w]
    out = dict(findings=findings, dims=dims, rules=rstat, groups=groups, offers=offers_all, errors=errors,
               representativeness={k: sum(p[k] for _, _, p in reps) / len(reps) for k in reps[0][2]} if reps else None,
               kpis=dict(raw=len(offers_all), eligible=eligible, duplicates=dups, stale=stale))
    if len(_CACHE) > 16: _CACHE.clear()
    _CACHE[key] = out
    return out

def score(ev):
    n = len(ev["offers"])
    dims = []
    for d, w in WEIGHTS.items():
        ok, total = ev["dims"][d]
        dims.append(dict(id=d, weight=w, score=round(100 * ok / total, 2) if total else None, passed=round(ok, 2), applicable=total, sample=n))
    avail = [x for x in dims if x["score"] is not None]
    tw = sum(x["weight"] for x in avail)
    for x in dims:
        x["normalized_weight"] = round(100 * x["weight"] / tw, 2) if x["score"] is not None else None
    cov = tw / sum(WEIGHTS.values())
    conf = None if not n else "Low" if n < 10 or cov < .6 else "Medium" if n < 50 or cov < .85 else "High"
    acc = ev["dims"]["accuracy"][1]
    return dict(overall=round(sum(x["score"] * x["weight"] for x in avail) / tw, 2) if avail and n else None, dimensions=dims, sample_size=n, coverage=round(cov, 3),
                confidence=conf, formula_version=FORMULA_VERSION, weights=WEIGHTS,
                formula="Σ(weight × dimension score) / Σ(weight of available dimensions); dimension = passed checks / applicable checks",
                accuracy=dict(verified_pct=round(100 * ev["dims"]["accuracy"][0] / acc, 2) if acc else None, verified_sample=acc,
                              estimated_reliability_pct=round(100 * ev["dims"]["credibility"][0] / ev["dims"]["credibility"][1], 2) if ev["dims"]["credibility"][1] else None),
                representativeness=ev["representativeness"])

# ---------------- audit runs + issues ----------------
def act(c, iid, action, frm, to, comment="", data=None, actor="manager"):
    c.execute("INSERT INTO audit_issue_actions(issue_id,ts,actor,action,from_status,to_status,comment,data) VALUES(?,?,?,?,?,?,?,?)",
              (iid, time.time(), actor, action, frm, to, comment, json.dumps(data) if data else None))

def create_run(s, trigger="manual"):
    """-> (run_id, created). An identical scope that is already queued/running is returned instead of starting another."""
    h = hashlib.sha1(json.dumps(s, sort_keys=True).encode()).hexdigest()[:16]
    with db._lock, db.conn() as c:
        try:
            return c.execute("INSERT INTO audit_runs(scope,scope_hash,trigger,status,created) VALUES(?,?,?,'Queued',?)", (json.dumps(s), h, trigger, time.time())).lastrowid, True
        except sqlite3.IntegrityError:
            return c.execute("SELECT id FROM audit_runs WHERE scope_hash=? AND status IN ('Queued','Running')", (h,)).fetchone()[0], False

_RUN = threading.Lock()
def execute(rid):
    with _RUN:
        t0 = time.time()
        try:
            s = json.loads(q("SELECT scope FROM audit_runs WHERE id=?", (rid,))[0]["scope"])
            with db._lock, db.conn() as c: c.execute("UPDATE audit_runs SET status='Running',started=? WHERE id=?", (t0, rid))
            _CACHE.clear(); ev = evaluate(s)
            ids, new, now = [], 0, time.time()
            with db._lock, db.conn() as c:
                seen = set()
                for f in ev["findings"]:
                    if f["fingerprint"] in seen: continue
                    seen.add(f["fingerprint"])
                    vals = (rid, f["offer_id"], f["run_id"], f["severity"], f["confidence"], json.dumps(f["observed"]), json.dumps(f["expected"]), json.dumps(f["evidence"]))
                    old = c.execute("SELECT id,status FROM audit_issues WHERE fingerprint=?", (f["fingerprint"],)).fetchone()
                    if old:
                        status = "Reopened" if old["status"] == "Resolved" else old["status"]
                        c.execute("UPDATE audit_issues SET audit_run_id=?,offer_id=?,run_id=?,severity=?,confidence=?,observed=?,expected=?,evidence=?,status=?,occurrences=occurrences+1,active=1,last_seen=? WHERE id=?",
                                  vals + (status, now, old["id"]))
                        if status != old["status"]: act(c, old["id"], "reopen", old["status"], status, "Detected again", actor="system")
                        ids.append(old["id"])
                    else:
                        cols = ("fingerprint", "product_id", "model_idx", "marketplace_key", "dimension", "issue_type", "field_name")
                        iid = c.execute("INSERT INTO audit_issues(%s,audit_run_id,offer_id,run_id,severity,confidence,observed,expected,evidence,status,occurrences,active,first_seen,last_seen,updated) VALUES(%s,'New',1,1,?,?,?)"
                                        % (",".join(cols), ",".join("?" * 15)), tuple(f[k] for k in cols) + vals + (now, now, now)).lastrowid
                        act(c, iid, "detected", None, "New", actor="system"); ids.append(iid); new += 1
                if not s.get("match"):   # issues of the audited scope that were not detected this time are no longer current (kept, never deleted)
                    for g in ev["groups"]:
                        sql, a = "UPDATE audit_issues SET active=0 WHERE product_id=? AND model_idx=? AND COALESCE(audit_run_id,0)!=?", [g["run"]["product_id"], g["run"]["model_idx"], rid]
                        if s.get("marketplace"): sql += " AND marketplace_key=?"; a.append(s["marketplace"])
                        c.execute(sql, a)
            sc_ = score(ev)
            open_ = [i for i in issue_rows(s, ids=ids) if i["status"] not in CLOSED]
            summary = dict(kpis=dict(ev["kpis"], flagged=len(open_), pending=sum(i["status"] in ("New", "Reopened", "Investigating") for i in open_)), score=sc_,
                           distribution=dict(Counter(i["issue_type"] for i in open_)), severity=dict(Counter(i["severity"] for i in open_)), issue_ids=ids, new_issues=new, rules=ev["rules"])
            R = rules()
            with db._lock, db.conn() as c:
                c.execute("UPDATE audit_runs SET status=?,finished=?,duration=?,scanned=?,rules=?,issues=?,rule_versions=?,summary=?,errors=? WHERE id=?",
                          ("Partial" if ev["errors"] else "Completed", time.time(), time.time() - t0, len(ev["offers"]), sum(r["enabled"] for r in R.values()), len(ids),
                           json.dumps({k: v["version"] for k, v in R.items()}), json.dumps(summary), json.dumps(ev["errors"][:50]), rid))
        except Exception as e:
            with db._lock, db.conn() as c:
                c.execute("UPDATE audit_runs SET status='Failed',finished=?,duration=?,errors=? WHERE id=?", (time.time(), time.time() - t0, json.dumps([type(e).__name__ + ": " + str(e)[:200]]), rid))
        finally:
            _CACHE.clear()

def run_row(r, full=False):
    r = dict(r)
    for k in ("scope", "summary", "errors", "rule_versions"): r[k] = json.loads(r[k]) if r[k] else None
    r.pop("scope_hash", None)
    if r["summary"] and not full:
        r["summary"].pop("issue_ids", None); r["summary"].pop("rules", None)
    return r

def issue_rows(s, ids=None, severity=None, type_=None, status=None, search=None, include_inactive=False):
    where, a = [], []
    if ids is not None:
        if not ids: return []
        where.append("i.id IN (%s)" % ",".join(str(int(x)) for x in ids))
    elif not include_inactive: where.append("i.active=1")
    for col, v in (("i.product_id", s.get("product_id")), ("i.model_idx", s.get("model_idx")), ("i.marketplace_key", s.get("marketplace")),
                   ("i.severity", severity), ("i.issue_type", type_), ("i.status", status)):
        if v not in (None, "", "All"): where.append(col + "=?"); a.append(v)
    if s.get("match"): where.append("o.match=?"); a.append(s["match"])
    if ids is None:
        lo, hi = period(s); where.append("i.last_seen>=? AND i.first_seen<=?"); a += [lo, hi]
    if search:
        where.append("(i.issue_type LIKE ? OR i.field_name LIKE ? OR i.marketplace_key LIKE ? OR p.title LIKE ? OR o.seller LIKE ? OR o.title LIKE ?)"); a += ["%" + search[:80] + "%"] * 6
    rows = q("""SELECT i.*,p.title product,p.models models,o.seller,o.title offer_title FROM audit_issues i LEFT JOIN products p ON p.id=i.product_id
                LEFT JOIN offers o ON o.id=i.offer_id %s""" % ("WHERE " + " AND ".join(where) if where else ""), a)
    for r in rows:
        models = json.loads(r.pop("models") or "[]")
        r["variant"] = models[r["model_idx"]] if r["model_idx"] < len(models) else None
        r["marketplace"] = (BY_KEY.get(r["marketplace_key"]) or {"name": r["marketplace_key"]})["name"]
        r["issue_id"] = r["id"]
        for k in ("observed", "expected", "evidence"): r[k] = json.loads(r[k]) if r[k] else None
    return rows

def apply_action(iid, action, comment="", status=None):
    """Manager actions: status change, comment, duplicate / match decision. All append-only, nothing is deleted."""
    rows = issue_rows({}, ids=[iid])
    if not rows: raise LookupError("issue not found")
    i = rows[0]; new, data = i["status"], None
    if action == "status":
        if status not in STATUSES: raise ValueError("unknown status")
        new = status
    elif action == "comment":
        if not comment.strip(): raise ValueError("comment is empty")
    elif action in DECISIONS:
        new = dict(same_listing="Confirmed", keep_separate="False Positive", confirm_match="Resolved", reject_match="Resolved", manual_review="Investigating", undo="Reopened")[action]
        offer = (q("SELECT * FROM offers WHERE id=?", (i["offer_id"],)) or [None])[0]
        if action in ("confirm_match", "reject_match"):
            if not offer: raise ValueError("this issue has no source offer")
            sg = " ".join(sorted(scraper.tokens(offer["title"])))
            prev = [v["verdict"] for v in db.verdicts(offer["product_id"]) if v["key"] == offer["key"] and v["url"] == offer["url"]]
            db.add_verdict(offer["product_id"], offer["key"], offer["url"], offer["title"], sg, "confirmed" if action == "confirm_match" else "rejected")
            data = dict(previous_verdict=prev[-1] if prev else None, offer_id=offer["id"])
        if action == "undo":
            last = q("SELECT action,data FROM audit_issue_actions WHERE issue_id=? AND action IN ('confirm_match','reject_match') ORDER BY id DESC LIMIT 1", (iid,))
            if last and offer:
                d = json.loads(last[0]["data"] or "{}")
                db.add_verdict(offer["product_id"], offer["key"], offer["url"], offer["title"], " ".join(sorted(scraper.tokens(offer["title"]))), d.get("previous_verdict") or "clear")
    else:
        raise ValueError("unknown action")
    with db._lock, db.conn() as c:
        c.execute("UPDATE audit_issues SET status=?,updated=? WHERE id=?", (new, time.time(), iid))
        act(c, iid, action, i["status"], new, comment[:2000], data)
    _CACHE.clear()
    return new

# ---------------- impact + lineage (in memory, read only) ----------------
def price_view(clean, now):
    if not clean: return dict(count=0, median=None, weighted_mean=None, trimmed_mean=None, min=None, max=None, markets=0, reference=None)
    m = {x["id"]: x["value"] for x in analytics.methods(clean, now)}
    return dict(count=len(clean), median=m["median"], weighted_mean=m["wmean"], trimmed_mean=m["tmean"], min=min(o["price"] for o in clean), max=max(o["price"] for o in clean),
                markets=len({o["key"] for o in clean}), reference=m["wmean"])

def impact(issue):
    groups, _ = dataset(dict(days=3650, product_id=issue["product_id"], model_idx=issue["model_idx"]))
    if not groups or not issue["offer_id"] or groups[0]["run"]["id"] != issue["run_id"]: return None
    g = groups[0]; offs = g["offers"]
    target = next((o for o in offs if o.get("id") == issue["offer_id"]), None)
    if not target: return None
    drop = {m["id"] for m in issue["evidence"].get("members", [])[1:]} if issue["issue_type"] == "Duplicate Listing" else {issue["offer_id"]}
    now = time.time()
    before = price_view([o for o in offs if o["eligible"]], now)
    after = price_view(analytics.eligible([o for o in offs if o.get("id") not in drop])[0], now)
    ch = None if not before["reference"] or not after["reference"] else (after["reference"] / before["reference"] - 1) * 100
    return dict(assumption="the flagged record(s) are excluded", excluded_offer_ids=sorted(drop), was_eligible=target["eligible"], before=before, after=after, reference_change_pct=ch)

def lineage(offer_id):
    o = (q("""SELECT o.*,s.first_ts,s.changed_ts,s.last_ts,r.query,r.ts run_ts,r.failed,r.model_idx FROM offers o LEFT JOIN runs r ON r.id=o.run_id
              LEFT JOIN offer_state s ON s.url=o.url WHERE o.id=?""", (offer_id,)) or [None])[0]
    if not o: return None
    carried = any(f.get("key") == o["key"] for f in json.loads(o["failed"] or "[]"))
    issues = q("SELECT id,issue_type,status,dimension FROM audit_issues WHERE offer_id=?", (offer_id,))
    hist = q("SELECT a.ts,a.actor,a.action,a.to_status FROM audit_issue_actions a JOIN audit_issues i ON i.id=a.issue_id WHERE i.offer_id=? ORDER BY a.id", (offer_id,))
    step = lambda n, **kw: dict(step=n, **kw)
    return dict(offer_id=offer_id, product_id=o["product_id"], model_idx=o["model_idx"], chain=[
        step("Source", marketplace=o["marketplace"], url=o["url"], seller=o["seller"] or None, source_time=o["src_ts"]),
        step("Capture", run_id=o["run_id"], captured=o["ts"], first_observed=o["first_ts"], last_price_change=o["changed_ts"], last_observed=o["last_ts"]),
        step("Extraction", title=o["title"], carried_forward=carried, parser_version=None),
        step("Matching", match=o["match"], reason=o["why"], query=o["query"]),
        step("Currency normalization", original=o["price_orig"], currency=o["currency"], usd=o["price_usd"], million_toman=o["price"]),
        step("Validation", issues=issues),
        step("Anomaly detection", anomalies=[x for x in issues if x["issue_type"] == "Price Anomaly"]),
        step("Pricing analysis / review", history=hist)])

# ---------------- duplicates, profiling, sources ----------------
FIELDS = dict(price="numeric", price_usd="numeric", price_orig="numeric", marketplace="category", currency="category", match="category", seller="text", title="text", url="url", ts="time", src_ts="time")

def profile(s, field):
    ev = evaluate(s); offs = ev["offers"]; n = len(offs)
    vals = [o.get(field) for o in offs]
    have = [v for v in vals if v not in (None, "")]
    kind = FIELDS[field]
    c = Counter(have)
    out = dict(field=field, semantic_type=kind, data_type="number" if kind in ("numeric", "time") else "text", total=n, nulls=n - len(have),
               null_pct=round(100 * (n - len(have)) / n, 2) if n else None, distinct=len(c), cardinality=round(len(c) / len(have), 4) if have else None,
               top=[[str(k)[:80], v] for k, v in c.most_common(8)])
    if kind in ("numeric", "time") and have:
        x = sorted(have); med = st.median(x)
        qs = st.quantiles(x, n=4, method="inclusive") if len(x) > 1 else [x[0]] * 3
        out.update(min=x[0], max=x[-1], median=med, q1=qs[0], q3=qs[2], iqr=qs[2] - qs[0], mad=st.median([abs(v - med) for v in x]))
        if kind == "numeric":
            out.update(mean=st.fmean(x), stdev=st.stdev(x) if len(x) > 1 else None)
            w = (x[-1] - x[0]) / 12 or 1; h = [0] * 12
            for v in x: h[min(11, int((v - x[0]) / w))] += 1
            out["histogram"] = [[x[0] + i * w, h[i]] for i in range(12)]
    elif have:
        ln = [len(str(v)) for v in have]
        pat = Counter(re.sub(r"[A-Za-z\u0600-\u06ff]+", "a", re.sub(r"\d+", "9", str(v)))[:30] for v in have)
        out.update(length=dict(min=min(ln), max=max(ln), mean=round(st.fmean(ln), 1)), patterns=[list(x) for x in pat.most_common(5)])
    return out

def _pearson(a, b):
    p = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    if len(p) < 3: return None
    try: return round(st.correlation([x for x, _ in p], [y for _, y in p]), 4)
    except st.StatisticsError: return None

def _cramers(pairs):
    a, b, ab, n = Counter(x for x, _ in pairs), Counter(y for _, y in pairs), Counter(pairs), len(pairs)
    k = min(len(a), len(b)) - 1
    if n < 3 or k < 1: return None
    chi = sum((ab[(x, y)] - a[x] * b[y] / n) ** 2 / (a[x] * b[y] / n) for x in a for y in b)
    return round(math.sqrt(chi / n / k), 4)

def _kmeans(v, k=3):
    v = sorted(math.log(x) for x in v if x and x > 0)
    if len(set(v)) < k: return None
    cs = [v[int((i + .5) * len(v) / k)] for i in range(k)]
    for _ in range(25):
        gs = [[] for _ in cs]
        for x in v: gs[min(range(k), key=lambda i: abs(x - cs[i]))].append(x)
        cs = [st.fmean(g) if g else cs[i] for i, g in enumerate(gs)]
    return [dict(size=len(g), min=math.exp(min(g)), max=math.exp(max(g))) for g in gs if g]

def multi_profile(s):
    offs = evaluate(s)["offers"]; n = len(offs)
    nums = ("price", "price_usd", "price_orig")
    corr = [[a, b, _pearson([o.get(a) for o in offs], [o.get(b) for o in offs])] for i, a in enumerate(nums) for b in nums[i + 1:]]
    cats = ("key", "match", "currency")
    assoc = [[a, b, _cramers([(o.get(a), o.get(b)) for o in offs])] for i, a in enumerate(cats) for b in cats[i + 1:]]
    combos = []
    for cols in (("key", "listing_id"), ("product_id", "model_idx"), ("key", "url"), ("key", "seller", "url"), ("id",)):
        rows = [tuple(listing_id(o.get("url")) if c == "listing_id" else o.get(c) for c in cols) for o in offs]
        rows = [r for r in rows if None not in r and "" not in r]
        combos.append(dict(columns=cols, rows=len(rows), distinct=len(set(rows)), unique=len(set(rows)) == len(rows) if rows else None))
    fds = []
    for a, b in (("key", "currency"), ("url", "price"), ("url", "title"), ("seller", "key"), ("product_id", "key")):
        g = defaultdict(Counter)
        for o in offs:
            if o.get(a) and o.get(b) is not None: g[o[a]][o[b]] += 1
        tot = sum(sum(v.values()) for v in g.values())
        fds.append(dict(lhs=a, rhs=b, confidence=round(sum(max(v.values()) for v in g.values()) / tot, 4) if tot else None, rows=tot))
    pids = {p["id"] for p in db.products8()}; runs = {r["id"] for r in q("SELECT id FROM runs")}
    inc = [dict(dependency=name, confidence=round(sum(o.get(f) in ref for o in offs) / n, 4) if n else None)
           for name, f, ref in (("offers.product_id ⊆ products.id", "product_id", pids), ("offers.run_id ⊆ runs.id", "run_id", runs), ("offers.key ⊆ markets", "key", set(BY_KEY) | {"manual"}))]
    return dict(sample=n, correlation=corr, association=assoc, clusters=_kmeans([o["price"] for o in offs]), unique_combinations=combos, functional_dependencies=fds,
                inclusion_dependencies=inc, composite_duplicates=n - len({(o["key"], o.get("seller"), o.get("url"), o["price"], o["product_id"], o["model_idx"]) for o in offs}),
                multivariate_outliers=[dict(id=o.get("id"), marketplace=o["marketplace"], price=o["price"], reason=o.get("anomaly_reason")) for o in offs if o.get("anomaly")])

def sources(s):
    """Per marketplace, from stored runs. Failed refreshes that kept previous data create no run row, so failure counts are a lower bound."""
    lo, hi = period(s)
    cond, a = "ts>=? AND ts<=?", [lo, hi]
    for k in ("product_id", "model_idx"):
        if k in s: cond += " AND %s=?" % k; a.append(s[k])
    runs = q("SELECT id,ts,markets,failed FROM runs WHERE " + cond, a)
    have = {(r["run_id"], r["key"]) for r in q("SELECT DISTINCT run_id,key FROM offers WHERE run_id IN (SELECT id FROM runs WHERE %s)" % cond, a)}
    ev = evaluate(s)
    st_ = defaultdict(lambda: dict(attempts=0, successful=0, failed=0, blocked=0, parse=0, unreachable=0, no_offers=0, last_success=None, last_failure=None))
    for r in runs:
        failed = {f.get("key"): f.get("kind") for f in json.loads(r["failed"] or "[]")}
        for k in json.loads(r["markets"] or "[]"):
            x = st_[k]; x["attempts"] += 1
            if k in failed:
                x["failed"] += 1; x[failed[k] if failed[k] in ("blocked", "parse", "unreachable") else "parse"] += 1; x["last_failure"] = max(x["last_failure"] or 0, r["ts"])
            elif (r["id"], k) in have:
                x["successful"] += 1; x["last_success"] = max(x["last_success"] or 0, r["ts"])
            else: x["no_offers"] += 1
    nf = Counter(f["marketplace_key"] for f in ev["findings"] if f["issue_type"] == "Not Found")
    out = []
    for k in sorted(set(st_) | {o["key"] for o in ev["offers"]}):
        if s.get("marketplace", k) != k: continue
        offs = [o for o in ev["offers"] if o["key"] == k]; n = len(offs)
        fs = [f for f in ev["findings"] if f["marketplace_key"] == k]
        rate = lambda *t: round(100 * len({f["offer_id"] for f in fs if f["issue_type"] in t}) / n, 2) if n else None
        x = st_[k]; comparable = x["successful"] + x["failed"]
        out.append(dict(key=k, marketplace=(BY_KEY.get(k) or {"name": k})["name"], **x, not_found=nf[k], offers=n, eligible=sum(o["eligible"] for o in offs),
                        reliability_pct=round(100 * x["successful"] / comparable, 2) if comparable else None, comparable_attempts=comparable,
                        anomaly_rate=rate("Price Anomaly"), matching_issue_rate=rate("Product Mismatch", "Variant Mismatch", "Unverified Match"),
                        missing_rate=rate("Missing Field", "Missing Seller", "Missing Title"), duplicate_rate=rate("Duplicate Listing"), stale_rate=rate("Stale Offer"),
                        avg_processing_s=None))
    return out

# ---------------- schedule ----------------
def scheduler():
    while True:
        time.sleep(60)
        try:
            h = db.get_setting("audit_schedule_h")
            if h:
                last = q("SELECT MAX(created) t FROM audit_runs WHERE trigger='scheduled'")[0]["t"] or 0
                if time.time() - last >= h * 3600:
                    rid, created = create_run(dict(days=30), "scheduled")
                    if created: execute(rid)
        except Exception:
            pass
