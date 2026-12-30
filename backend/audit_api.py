"""HTTP layer of Data Audit: {ok, data, meta, error} under /api/audit/*."""
import csv, io, json, threading, time
from flask import Blueprint, Response, request
import db, audit as A

bp = Blueprint("audit", __name__, url_prefix="/api/audit")
_sched = []

def register(app, compute):
    A.COMPUTE = compute
    A.init()
    app.register_blueprint(bp)

def start_scheduler():
    if not _sched:
        _sched.append(threading.Thread(target=A.scheduler, daemon=True)); _sched[0].start()

def out(data=None, status=200, error=None, **meta):
    meta.setdefault("generated_at", time.time())
    body = json.dumps(dict(ok=error is None, data=data, meta=meta, error=error), ensure_ascii=False, default=str)
    return Response(body, status, mimetype="application/json")

def fail(status, code, msg):
    return out(None, status, dict(code=code, message=msg))

@bp.errorhandler(Exception)
def on_error(e):
    if isinstance(e, (ValueError, TypeError)): return fail(400, "bad_request", str(e))
    if isinstance(e, LookupError): return fail(404, "not_found", str(e.args[0] if e.args else e))
    if getattr(e, "code", None): return fail(e.code, "http_error", e.description)
    return fail(500, "internal_error", type(e).__name__)   # no paths or internals in the response

def page(rows, default_sort, allowed):
    a = request.args
    sort = a.get("sort") or default_sort
    if sort not in allowed: raise ValueError("unsupported sort field")
    n, size = max(1, int(a.get("page") or 1)), int(a.get("page_size") or 20)
    if not 1 <= size <= 200: raise ValueError("page_size must be 1..200")
    rank = {s: i for i, s in enumerate(A.SEVERITIES)}
    key = (lambda r: rank.get(r[sort], 9)) if sort == "severity" else (lambda r: (r[sort] is not None, r[sort] or 0 if isinstance(r[sort], (int, float)) else str(r[sort] or "")))
    rows = sorted(rows, key=key, reverse=a.get("order", "desc") != "asc")
    return rows[(n - 1) * size:n * size], dict(page=n, page_size=size, total=len(rows), pages=max(1, -(-len(rows) // size)))

def scope():
    return A.scope_of(request.args)

def filtered_issues(s, include_inactive=False):
    a = request.args
    ids = None
    if a.get("audit_run"):
        r = A.q("SELECT summary FROM audit_runs WHERE id=?", (int(a["audit_run"]),))
        if not r: raise LookupError("audit run not found")
        ids = json.loads(r[0]["summary"] or "{}").get("issue_ids", [])
    return A.issue_rows(s, ids=ids, severity=a.get("severity"), type_=a.get("issue_type"), status=a.get("status"), search=a.get("search"), include_inactive=include_inactive)

def history(s, limit=100):
    lo, hi = A.period(s)
    rows = A.q("SELECT * FROM audit_runs WHERE status IN ('Completed','Partial') AND created>=? AND created<=? ORDER BY id DESC LIMIT ?", (lo, hi, limit))
    want = {k: s.get(k) for k in ("product_id", "model_idx", "marketplace", "match")}
    return [r for r in map(A.run_row, rows) if {k: r["scope"].get(k) for k in want} == want][::-1]

@bp.get("/overview")
def overview():
    s = scope(); a = request.args
    hist = history(s)
    last = A.q("SELECT id,status,created,finished FROM audit_runs ORDER BY id DESC LIMIT 1")
    if a.get("audit_run"):
        r = A.q("SELECT * FROM audit_runs WHERE id=?", (int(a["audit_run"]),))
        if not r or not r[0]["summary"]: raise LookupError("audit run has no results")
        r = A.run_row(r[0]); summ, at, sample = r["summary"], r["finished"], r["scanned"]
        values, sc_ = summ["kpis"], summ["score"]
        hist = [h for h in hist if h["id"] < r["id"]]
        prev = hist[-1] if hist else None
    else:
        ev = A.evaluate(s); sc_, at, sample = A.score(ev), time.time(), len(ev["offers"])
        rows = [i for i in filtered_issues(s) if i["status"] not in A.CLOSED]
        audited = bool(A.q("SELECT 1 FROM audit_runs WHERE status IN ('Completed','Partial') LIMIT 1"))
        values = dict(ev["kpis"], flagged=len(rows) if audited else None, pending=sum(i["status"] in ("New", "Reopened", "Investigating") for i in rows) if audited else None)
        if not sample: values = {k: None if k != "raw" else 0 for k in values}
        earlier = [h for h in hist if not last or h["id"] != last[0]["id"]]
        prev = earlier[-1] if earlier else None
    meta = dict(raw=("Total Raw Offers", "offers", "offers of the latest stored run per product/model in the period, incl. manual entries"),
                eligible=("Pricing Eligible Offers", "offers", "analytics.eligible: not rejected, not anomalous, not unverified (same as pricing analysis)"),
                flagged=("Flagged Issues", "issues", "current audit issues not Resolved / False Positive / Ignored"),
                pending=("Pending Review", "issues", "current issues in New, Reopened or Investigating"),
                duplicates=("Duplicate Candidate Groups", "groups", "same marketplace and seller: URL, listing id or near-identical title with equal price"),
                stale=("Stale Sources", "sources", "product/model/marketplace older than its freshness interval"))
    kpis = [dict(id=k, label=l, unit=u, method=m, value=values.get(k), sample_size=sample, calculated_at=at,
                 previous=prev["summary"]["kpis"].get(k) if prev else None, previous_at=prev["finished"] if prev else None) for k, (l, u, m) in meta.items()]
    issues = filtered_issues(s)
    open_ = [i for i in issues if i["status"] not in A.CLOSED]
    dist = {}
    for i in open_: dist[i["issue_type"]] = dist.get(i["issue_type"], 0) + 1
    trend = [dict(run_id=h["id"], ts=h["finished"], overall=h["summary"]["score"]["overall"], flagged=h["summary"]["kpis"]["flagged"],
                  dimensions={d["id"]: d["score"] for d in h["summary"]["score"]["dimensions"]}) for h in history(s)]
    opts = dict(products=[dict(id=p["id"], title=p["title"], models=p["models"]) for p in db.products8()],
                markets=sorted({r["key"] for r in A.q("SELECT DISTINCT key FROM offers")}),
                issue_types=sorted({r["t"] for r in A.q("SELECT DISTINCT issue_type t FROM audit_issues")}),
                runs=A.q("SELECT id,status,created FROM audit_runs ORDER BY id DESC LIMIT 30"))
    return out(dict(kpis=kpis, score=sc_, distribution=dist, trend=trend, latest_run=last[0] if last else None, options=opts,
                    schedule_h=db.get_setting("audit_schedule_h")), scope=s, sample_size=sample)

@bp.get("/dimensions")
def dimensions():
    s = scope(); ev = A.evaluate(s)
    return out(A.score(ev), scope=s, sample_size=len(ev["offers"]))

@bp.get("/issues")
def issues():
    s = scope()
    rows, pg = page(filtered_issues(s, request.args.get("include_inactive") == "1"), "last_seen",
                    ("last_seen", "first_seen", "severity", "status", "issue_type", "marketplace", "id", "occurrences"))
    for r in rows: r.pop("evidence", None)
    return out(rows, scope=s, pagination=pg)

@bp.get("/issues/<int:iid>")
def issue(iid):
    rows = A.issue_rows({}, ids=[iid])
    if not rows: raise LookupError("issue not found")
    i = rows[0]
    offer = (A.q("SELECT * FROM offers WHERE id=?", (i["offer_id"],)) or [None])[0]
    related = A.q("SELECT id,issue_type,status,severity FROM audit_issues WHERE offer_id=? AND id!=? AND offer_id IS NOT NULL", (i["offer_id"], iid))
    grp = A.q("SELECT COUNT(*) n FROM audit_issues WHERE issue_type=? AND marketplace_key=? AND field_name=?", (i["issue_type"], i["marketplace_key"], i["field_name"]))[0]["n"]
    stats = None
    if offer:
        ps = [r["price"] for r in A.q("SELECT price FROM offers WHERE run_id=? AND price>0", (offer["run_id"],))]
        if ps:
            med = A.st.median(ps); mad = A.st.median([abs(p - med) for p in ps])
            stats = dict(reference_median=med, mad=mad, n=len(ps), difference_pct=(offer["price"] / med - 1) * 100 if med else None,
                         robust_z=(offer["price"] - med) / (1.4826 * mad) if mad else None, anomaly_k=A.analytics.anom_k())
    suggest = {"Duplicate Listing": "Compare the records and decide Same Listing or Keep Separate", "Price Anomaly": "Open the listing; label it Normal or Abnormal on Product Intelligence",
               "Unverified Match": "Confirm or reject the match", "Product Mismatch": "Reject the match if the listing is another product", "Variant Mismatch": "Reject the match if the variant differs",
               "Stale Offer": "Re-run the product analysis", "Failed Market": "Check network/proxy, then re-run the product", "Currency Unit": "Verify the price unit on the source"}
    return out(dict(issue=i, offer=offer, statistics=stats, related=related, recurring_group_size=grp, impact=A.impact(i),
                    suggested_action=suggest.get(i["issue_type"], "Verify the source record"),
                    history=A.q("SELECT * FROM audit_issue_actions WHERE issue_id=? ORDER BY id", (iid,))))

@bp.post("/issues/<int:iid>/actions")
def issue_action(iid):
    """iid 0 + body.issue_ids = bulk action."""
    b = request.get_json(silent=True) or {}
    ids = b.get("issue_ids") if iid == 0 else [iid]
    if not isinstance(ids, list) or not 1 <= len(ids) <= 200: raise ValueError("1..200 issue_ids required")
    ids = [int(x) for x in ids]
    if len(ids) > 1 and b.get("action") not in ("status", "comment"): raise ValueError("bulk actions: status or comment only")
    if len(A.issue_rows({}, ids=ids)) != len(set(ids)): raise LookupError("issue not found")
    return out({str(i): A.apply_action(i, b.get("action"), str(b.get("comment") or ""), b.get("status")) for i in ids})

@bp.get("/profiling")
def profiling():
    s = scope(); a = request.args
    if a.get("mode") == "multi": return out(A.multi_profile(s), scope=s)
    f = a.get("field") or "price"
    if f not in A.FIELDS: raise ValueError("unsupported field")
    return out(dict(A.profile(s, f), fields=list(A.FIELDS)), scope=s)

@bp.get("/duplicates")
def duplicates():
    s = scope()
    rows = [i for i in A.issue_rows(s, type_="Duplicate Listing", include_inactive=request.args.get("include_inactive") == "1")]
    rows, pg = page([dict(i, group_id=i["id"]) for i in rows], "last_seen", ("last_seen", "status", "id", "marketplace"))
    return out(rows, scope=s, pagination=pg)

@bp.post("/duplicates/<int:gid>/decision")
def duplicate_decision(gid):
    b = request.get_json(silent=True) or {}
    if b.get("decision") not in A.DECISIONS: raise ValueError("decision must be one of " + ", ".join(A.DECISIONS))
    if not A.q("SELECT 1 FROM audit_issues WHERE id=? AND issue_type='Duplicate Listing'", (gid,)): raise LookupError("duplicate group not found")
    return out(dict(group_id=gid, status=A.apply_action(gid, b["decision"], str(b.get("comment") or ""))))

def rule_list():
    last = A.q("SELECT summary FROM audit_runs WHERE status IN ('Completed','Partial') ORDER BY id DESC LIMIT 1")
    counts = json.loads(last[0]["summary"]).get("rules", {}) if last else {}
    return [dict(r, passed=counts.get(k, [None, None])[0], failed=counts.get(k, [None, None])[1]) for k, r in A.rules().items()]

@bp.get("/rules")
def get_rules():
    return out(rule_list(), history=A.q("SELECT * FROM audit_rules WHERE ts IS NOT NULL ORDER BY ts DESC LIMIT 100"))

@bp.post("/rules")
def reset_rules():
    b = request.get_json(silent=True) or {}
    if b.get("action") != "reset" or b.get("confirm") is not True: raise ValueError("send {action:'reset', confirm:true}")
    ids = [b["rule_id"]] if b.get("rule_id") else list(A.RULES)
    if any(i not in A.RULES for i in ids): raise LookupError("unknown rule")
    for i in ids: A.save_rule(i, reset=True)
    return out(rule_list())

@bp.put("/rules/<rid>")
def put_rule(rid):
    if rid not in A.RULES: raise LookupError("unknown rule")
    b = request.get_json(silent=True) or {}
    if not isinstance(b.get("params") or {}, dict) or set(b) - {"enabled", "severity", "params"}: raise ValueError("allowed: enabled, severity, params")
    return out(A.save_rule(rid, b.get("enabled"), b.get("severity"), b.get("params")))

@bp.post("/rules/<rid>/run")
def run_rule(rid):
    if rid not in A.RULES: raise LookupError("unknown rule")
    s = A.scope_of(request.get_json(silent=True) or {})
    ev = A.evaluate(s, only_rule=rid)
    fs = [{k: f[k] for k in ("offer_id", "marketplace_key", "field_name", "observed", "expected")} for f in ev["findings"] if f["evidence"]["rule"] == rid]
    return out(dict(rule=A.rules()[rid], passed=ev["rules"][rid][0], failed=ev["rules"][rid][1], failures=fs[:200]), scope=s, sample_size=len(ev["offers"]))

@bp.get("/sources")
def sources():
    s = scope()
    return out(A.sources(s), scope=s, note="failed refreshes that kept previous data are not stored as runs, so failures are a lower bound")

@bp.get("/lineage")
def lineage():
    d = A.lineage(int(request.args.get("offer_id") or 0))
    if not d: raise LookupError("offer not found")
    return out(d)

@bp.post("/runs")
def start_run():
    b = request.get_json(silent=True) or {}
    rid, created = A.create_run(A.scope_of(b))
    if created:
        if request.args.get("wait") == "1": A.execute(rid)
        else: threading.Thread(target=A.execute, args=(rid,), daemon=True).start()
    return out(A.run_row(A.q("SELECT * FROM audit_runs WHERE id=?", (rid,))[0]), 201 if created else 200, duplicate=not created)

@bp.get("/runs")
def runs():
    rows, pg = page([A.run_row(r) for r in A.q("SELECT * FROM audit_runs ORDER BY id DESC LIMIT 1000")], "id", ("id", "created", "status", "issues", "duration"))
    return out(rows, pagination=pg)

@bp.get("/runs/<int:rid>")
def run(rid):
    r = A.q("SELECT * FROM audit_runs WHERE id=?", (rid,))
    if not r: raise LookupError("audit run not found")
    d = A.run_row(r[0], full=True)
    cmp_ = request.args.get("compare")
    if cmp_:
        o = A.q("SELECT * FROM audit_runs WHERE id=?", (int(cmp_),))
        if not o or not o[0]["summary"] or not d["summary"]: raise LookupError("nothing to compare")
        o = A.run_row(o[0], full=True)
        a, b = set(o["summary"]["issue_ids"]), set(d["summary"]["issue_ids"])
        x, y = o["summary"]["score"]["overall"], d["summary"]["score"]["overall"]
        d["comparison"] = dict(with_run=o["id"], new_issues=sorted(b - a), gone_issues=sorted(a - b), score_change=None if x is None or y is None else round(y - x, 2))
    return out(d)

@bp.post("/schedule")
def schedule():
    h = (request.get_json(silent=True) or {}).get("hours")
    h = float(h) if h not in (None, "", 0) else None
    if h is not None and not 1 <= h <= 720: raise ValueError("hours must be 1..720 or empty")
    db.set_setting("audit_schedule_h", h)
    return out(dict(hours=h))

REPORTS = ("product", "variant", "marketplace", "validation", "trend", "issues")
def report(kind, s):
    if kind not in REPORTS: raise ValueError("type must be one of " + ", ".join(REPORTS))
    if kind == "marketplace": return A.sources(s)
    if kind == "validation":
        ev = A.evaluate(s)
        return [dict(rule=k, version=r["version"], enabled=r["enabled"], passed=ev["rules"][k][0], failed=ev["rules"][k][1]) for k, r in A.rules().items()]
    if kind == "trend":
        return [dict(run=h["id"], finished=h["finished"], overall=h["summary"]["score"]["overall"], **h["summary"]["kpis"]) for h in history(s, 1000)]
    if kind == "issues":
        cols = ("id", "product", "variant", "marketplace", "seller", "issue_type", "dimension", "field_name", "severity", "status", "observed", "expected", "occurrences", "first_seen", "last_seen", "offer_id")
        return [{k: r.get(k) for k in cols} for r in filtered_issues(s)]
    ev = A.evaluate(s); rows = []
    for key in sorted({(g["run"]["product_id"], g["run"]["model_idx"] if kind == "variant" else None) for g in ev["groups"]}, key=str):
        ids = dict(s, product_id=key[0], **({"model_idx": key[1]} if key[1] is not None else {}))
        e = A.evaluate(ids); sc_ = A.score(e)
        p = next(g["product"] for g in e["groups"])
        rows.append(dict(product=p["title"], variant=p["models"][key[1]] if key[1] is not None and key[1] < len(p["models"]) else None,
                         score=sc_["overall"], confidence=sc_["confidence"], **e["kpis"]))
    return rows

@bp.get("/reports")
def reports():
    s = scope()
    return out(report(request.args.get("type") or "product", s), scope=s)

@bp.get("/export")
def export():
    s = scope(); a = request.args
    kind, fmt = a.get("type") or "issues", a.get("format") or "csv"
    if fmt not in ("csv", "json"): raise ValueError("format must be csv or json")
    rows = report(kind, s)[:10000]
    name = "pricemind-audit-%s-%s.%s" % (kind, time.strftime("%Y%m%d"), fmt)
    if fmt == "json":
        body, mime = json.dumps(dict(scope=s, generated_at=time.time(), rows=rows), ensure_ascii=False), "application/json"
    else:
        f = io.StringIO()
        def cell(v):
            v = json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
            return "'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" else v   # spreadsheet formula injection guard
        if rows:
            w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader()
            w.writerows({k: cell(v) for k, v in r.items()} for r in rows)
        body, mime = "\ufeff" + f.getvalue(), "text/csv"
    return Response(body, mimetype=mime, headers={"Content-Disposition": 'attachment; filename="%s"' % name})
