"""v8 analytics: price-anomaly detector, robust statistics (+ shown maths), margin, volatility, freshness, events and the
pricing decision pipeline: Context -> Gates -> Estimators(+Modifiers) -> Aggregator -> Constraints -> Guardrails -> Veto (ACT/WAIT/HOLD)."""
import math, statistics as st, time
import db

MW = {"confirmed": 1.0, "probable": .8, "unverified": .4}
def fm(v):   # million Toman -> readable Toman
    return "{:,.0f}".format(v * 1e6)

# ---------------- anomaly detector ----------------
def anom_k():
    ls = db.labels()[:50]
    k = 3.5 + .25 * sum(1 for l in ls if l["label"] == "normal" and l["flagged"]) - .25 * sum(1 for l in ls if l["label"] == "abnormal" and not l["flagged"])
    return min(6.0, max(2.5, k))

def _flag(o, grp, k):
    """Robust modified z-score on log price against its reference group (+ hard ratio rules)."""
    ps = [x["price"] for x in grp if x["price"] > 0]
    if len(ps) < 3 or o["price"] <= 0: return ""
    med = st.median(ps); r = o["price"] / med; why = ""
    if len(ps) >= 5:
        lp = [math.log(p) for p in ps]; c = st.median(lp)
        mad = max(st.median([abs(x - c) for x in lp]) * 1.4826, .04)
        z = (math.log(o["price"]) - c) / mad
        if abs(z) > k: why = "robust z=%.1f (limit %.1f), %+.0f%% vs median" % (z, k, (r - 1) * 100)
    if not why and (r > 2.2 or r < .45 or (len(ps) < 5 and (r > 1.6 or r < .6))): why = "%+.0f%% vs market median" % ((r - 1) * 100)
    if why and (8 <= r <= 12.5 or .08 <= r <= .125): why += " (looks like a Rial/Toman unit error)"
    return why

def detect(offers, labels, k=None):
    """Annotates offers: anomaly, anomaly_reason. Iranian and foreign prices legitimately differ, so each offer is judged against
    its own region group (when it has >=4 members) and only against hard ratio limits across the whole market. User labels always win."""
    k = k or anom_k()
    def lab(o):
        ou = (o.get("url") or "").strip()
        for l in reversed(labels):
            lu = (l.get("url") or "").strip()
            if l["key"] == o["key"] and ((lu and ou and lu == ou) or abs(l["price"] - o["price"]) < 1e-9):
                return l["label"]
    base = [o for o in offers if o.get("match") != "rejected" and lab(o) != "abnormal"]
    pool = [o for o in base if o.get("match") != "unverified"] or base
    for o in offers:
        o["anomaly"], o["anomaly_reason"], l = False, "", lab(o)
        o["user_label"] = l if l in ("normal", "abnormal") else None
        if l == "abnormal":
            o["anomaly"], o["anomaly_reason"] = True, "marked abnormal by you"; continue
        if l == "normal" or o.get("match") == "rejected": continue
        grp = [x for x in pool if x.get("region") == o.get("region") and x is not o]
        grp = grp + [o] if len(grp) >= 3 else pool
        why = _flag(o, grp, k)
        if not why and grp is not pool:
            allp = [x["price"] for x in pool if x["price"] > 0]
            if len(allp) >= 5 and o["price"] > 0:
                med_all = st.median(allp)
                if med_all > 0:
                    r = o["price"] / med_all
                    if r > 3 or r < .3: why = "%+.0f%% vs whole market median" % ((r - 1) * 100)
        if why: o["anomaly"], o["anomaly_reason"] = True, why
    return offers

# ---------------- statistics ----------------
def _ref(o):
    return dict(price=o["price"], marketplace=o["marketplace"], seller=o.get("seller") or "", url=o.get("url") or "", key=o["key"], title=o.get("title") or "", user_label=o.get("user_label"))

def _age_days(o, now):
    t = o.get("updated_ts")
    return max(0, (now - t) / 86400) if t else None

def weights(clean, now):
    cnt = {}
    for o in clean: cnt[o["key"]] = cnt.get(o["key"], 0) + 1
    out = []
    for o in clean:
        a = _age_days(o, now)
        rec = .6 if a is None else max(.2, .5 ** (a / 7))
        out.append(MW.get(o["match"], .4) * rec / math.sqrt(cnt[o["key"]]))
    return out

def methods(clean, now):
    ps = [o["price"] for o in clean]
    if not ps: return []
    n, s = len(ps), sorted(ps)
    w = weights(clean, now)
    mean, med = sum(ps) / n, st.median(ps)
    tw = sum(w)
    wm = sum(a * b for a, b in zip(w, ps)) / tw if tw > 0 else mean
    cut = int(n * .1)
    tm = sum(s[cut:n - cut]) / len(s[cut:n - cut])
    top = sorted(zip(w, ps, clean), key=lambda x: -x[0])[:6]
    return [
     dict(id="wmean", name="Weighted mean (recommended)", value=wm, formula="Σ wᵢ·pᵢ / Σ wᵢ ,  wᵢ = match(1/.8/.4) × recency(0.5^(age/7d)) / √(offers in same market)",
          steps=["Σ wᵢ·pᵢ = %.4f" % sum(a * b for a, b in zip(w, ps)), "Σ wᵢ = %.4f" % sum(w), "= %s / %s = %s Toman" % ("%.4f" % sum(a * b for a, b in zip(w, ps)), "%.4f" % sum(w), fm(wm))]
          + ["top weights: " + " | ".join("%s %s w=%.3f" % (o["marketplace"], fm(p), x) for x, p, o in top)]),
     dict(id="mean", name="Arithmetic mean", value=mean, formula="Σ pᵢ / n", steps=["Σ pᵢ = %s Toman" % fm(sum(ps)), "n = %d" % n, "= %s Toman" % fm(mean)]),
     dict(id="median", name="Median", value=med, formula="middle value of sorted prices (mean of two middles if n even)",
          steps=["sorted: " + ", ".join(fm(x) for x in s[:8]) + (" …" if n > 8 else ""), "n = %d → %s Toman" % (n, fm(med))]),
     dict(id="tmean", name="Trimmed mean (10%)", value=tm, formula="mean after dropping the lowest and highest 10%",
          steps=["drop %d low + %d high of %d" % (cut, cut, n), "kept sum = %s / %d" % (fm(sum(s[cut:n - cut])), len(s[cut:n - cut])), "= %s Toman" % fm(tm)]),
    ]

def per_market(clean):
    by = {}
    for o in clean: by.setdefault(o["key"], []).append(o)
    out = []
    for k, v in by.items():
        v.sort(key=lambda o: o["price"])
        out.append(dict(key=k, marketplace=v[0]["marketplace"], region=v[0].get("region", ""), n=len(v), min=_ref(v[0]), max=_ref(v[-1])))
    return out

def volatility(hist, clean):
    meds = [h["median"] for h in hist][-30:]
    rets = [math.log(b / a) for a, b in zip(meds, meds[1:]) if a > 0 and b > 0]
    disp = None
    if len(clean) >= 3:
        ps = [o["price"] for o in clean]; m = st.median(ps)
        disp = st.median([abs(p - m) for p in ps]) / m * 100 if m else None
    vol = st.pstdev(rets) * 100 if len(rets) >= 3 else None
    x = vol if vol is not None else disp
    lab = "n/a" if x is None else "Low" if x < 3 else "Moderate" if x < 8 else "High"
    return dict(pct=None if x is None else round(x, 2), label=lab, run_vol=vol, dispersion=disp, runs=len(meds),
                basis="std-dev of run-to-run log changes of the market median" if vol is not None else "robust price dispersion (MAD/median) – needs ≥4 runs for time volatility")

def clean_history(pid, mi, cur_keys):
    """Median per past run, using only runs that covered >=60% of today's markets (so a failed market does not fake volatility)."""
    with db.conn() as c:
        rows = c.execute("SELECT r.id, r.ts, o.key, o.price, o.match FROM runs r JOIN offers o ON o.run_id=r.id WHERE r.product_id=? AND r.model_idx=? AND o.price>0 AND o.key!='manual' AND o.match NOT IN ('rejected','unverified') ORDER BY r.ts", (pid, mi)).fetchall()
    runs = {}
    for r in rows: runs.setdefault((r["id"], r["ts"]), []).append(r)
    cur_keys = {k for k in cur_keys if k != "manual"}
    out = []
    for (rid, ts), v in sorted(runs.items(), key=lambda x: x[0][1]):
        if cur_keys and len({x["key"] for x in v} & cur_keys) < max(1, .6 * len(cur_keys)): continue
        out.append(dict(ts=ts, median=st.median([x["price"] for x in v])))
    return out

def margin(clean, cost):
    if not cost or not clean: return None
    m = sorted(o["price"] - cost for o in clean)
    q = lambda p: m[min(len(m) - 1, int(p * (len(m) - 1) + .5))]
    med_p = st.median(o["price"] for o in clean)
    med_m = st.median(m)
    return dict(cost=cost, median=med_m, p25=q(.25), p75=q(.75), pct=med_m / cost * 100,
                markup_pct=med_m / cost * 100, margin_pct=(med_m / med_p * 100) if med_p > 0 else 0.0,
                pct_lo=q(.25) / cost * 100, pct_hi=q(.75) / cost * 100)

def freshness(offers, now):
    cfg = db.get_setting("freshness") or {}
    dflt = cfg.get("default_h", 24)
    by = {}
    for o in offers:
        t = o.get("updated_ts")
        if t and (o["key"] not in by or t > by[o["key"]]["ts"]):
            by[o["key"]] = dict(key=o["key"], marketplace=o["marketplace"], ts=t, kind=o.get("updated_kind"))
    for k, v in by.items():
        v["interval_h"] = (cfg.get("markets") or {}).get(k, dflt)
        v["custom"] = k in (cfg.get("markets") or {})
        v["age_h"] = (now - v["ts"]) / 3600
        v["stale"] = v["age_h"] > v["interval_h"]
    return dict(default_h=dflt, markets=sorted(by.values(), key=lambda x: -x["age_h"]))

# ---------------- decision pipeline ----------------
def fx_info(prod):
    """Dollar context for the product: live rate, 24h / 7d move, and the replacement-cost factor when the cost follows the dollar."""
    try:
        import fx
        u = fx.get_usd_toman()["value"]
        ch24, ch7 = fx.change_pct("USD", 24), fx.change_pct("USD", 168)
    except Exception:
        return None
    ref, linked = prod.get("cost_ref"), bool(prod.get("fx_linked"))
    factor = max(.5, min(3.0, u / ref)) if linked and ref and ref > 0 else 1.0
    return dict(usd=u, ch24=None if ch24 is None else round(ch24, 2), ch7=None if ch7 is None else round(ch7, 2), linked=linked, ref=ref, factor=round(factor, 4))

def trend(hist):
    h = [x for x in hist if x["median"] > 0][-8:]
    if len(h) < 3 or h[-1]["ts"] - h[0]["ts"] < 3600:
        return dict(label="n/a", pct=None, runs=len(h))
    pct = (h[-1]["median"] / h[0]["median"] - 1) * 100
    return dict(label="rising" if pct > 1.5 else "falling" if pct < -1.5 else "flat", pct=round(pct, 2), runs=len(h))

def _winp(p, clean, scale):
    """Smooth share of (match-weighted) clean offers that are priced above p = chance that a price-comparing buyer picks us."""
    tw = s_ = 0.0
    for o in clean:
        w = MW.get(o.get("match"), .4)
        z = max(-30, min(30, (o["price"] - p) / scale))
        s_ += w / (1 + math.exp(-z)); tw += w
    return s_ / tw if tw else 0.0

def user_bias(pid):
    """What the user does with our suggestions: median relative deviation of overrides (approvals count as 0). Needs >=3 decisions."""
    d = [x for x in db.decisions(pid, 20) if x.get("action") in ("override", "approve") and x.get("suggested") and x.get("price")]
    if len(d) < 3: return None
    dev = [(x["price"] / x["suggested"] - 1) if x["action"] == "override" else 0.0 for x in d]
    b = st.median(dev)
    return dict(n=len(d), bias=max(-.04, min(.04, b)), overrides=sum(1 for x in d if x["action"] == "override"))

def decide(prod, clean, offers, an, fr, vol, now):
    n = len(clean); markets = len({o["key"] for o in clean})
    stale = {m["key"] for m in fr["markets"] if m["stale"]}
    fresh = sum(1 for o in clean if o["key"] not in stale) / n if n else 0
    raw = [o for o in offers if o.get("match") != "rejected"]
    ash = sum(1 for o in raw if o.get("anomaly")) / len(raw) if raw else 0
    mq = sum(MW.get(o["match"], .4) for o in clean) / n if n else 0
    nl = len(db.labels(prod["id"])) + len(db.decisions(prod["id"]))
    g = dict(sample=0 if n < 2 else .25 if n == 2 else .5 if n < 5 else .85 if n < 8 else 1.0,
             coverage=0 if not markets else {1: .35, 2: .6, 3: .85}.get(markets, 1.0),
             freshness=.4 + .6 * fresh, anomaly=1.0 if ash < .15 else .8 if ash < .3 else .5, match=mq, trust=.85 + .15 * min(1, nl / 10))
    gw = dict(sample=.35, coverage=.2, freshness=.15, anomaly=.1, match=.1, trust=.1)
    conf = 100 * math.prod(max(g[k], 1e-6) ** gw[k] for k in g) if n else 0
    gnote = dict(sample="%d clean offers" % n, coverage="%d markets" % markets, freshness="%.0f%% of offers fresh" % (fresh * 100),
                 anomaly="%.0f%% flagged" % (ash * 100), match="avg match %.2f" % mq, trust="%d user labels/decisions (more = better trained)" % nl)
    gates = [dict(name=k, weight=round(g[k], 3), note=gnote[k]) for k in g]
    ps = sorted(o["price"] for o in clean)
    ir = sorted(o["price"] for o in clean if o.get("region") == "IR")
    cost = prod.get("cost")
    fxi = fx_info(prod)
    cost_eff = cost * fxi["factor"] if cost and fxi else cost      # replacement cost when the cost follows the dollar
    mm = prod.get("min_margin") if prod.get("min_margin") is not None else 3.0
    lo = cost_eff * (1 + mm / 100) if cost_eff else None
    hi = max(ps) if ps else None
    med = st.median(ps) if ps else None
    scale = max(.012 * med, 1e-6) if med else 1.0
    tr = an.get("trend") or dict(label="n/a", pct=None)
    # profit-optimal price on the demand-proxy curve: argmax (p - cost) * P(win)
    def grid(a_, b_, k=80): return [a_ + (b_ - a_) * i / k for i in range(k + 1)]
    best = None
    if n >= 3 and cost_eff:
        top = min(hi * 1.02, med * 1.25) if hi else med * 1.25
        cand = [p for p in grid(max(lo, med * .8), max(top, lo * 1.001)) if p >= lo]
        if cand: best = max(cand, key=lambda p: (p - cost_eff) * _winp(p, clean, scale))
    est = []
    if n:
        s = an["stats"]
        est = [dict(id="median", value=s["median"], base=1.0, gate=min(g["sample"], g["coverage"])),
               dict(id="wmean", value=s["wmean"], base=.8, gate=g["freshness"] * g["match"]),
               dict(id="tmean", value=s["tmean"], base=.6, gate=g["sample"]),
               dict(id="p25_competitive", value=ps[int(.25 * (n - 1))], base=.5, gate=g["sample"])]
        if len(ir) >= 3: est.append(dict(id="iran_median", value=st.median(ir), base=.9, gate=g["sample"]))
        if best: est.append(dict(id="profit_optimal", value=best, base=.7, gate=min(g["sample"], g["coverage"]) * g["match"]))
    mods = []
    x = vol["pct"]
    strat = "neutral"
    if x is not None and x >= 8: strat = "defensive"
    elif x is not None and x < 3 and n >= 5: strat = "competitive"
    for e in est:
        e["mod"] = 1.0
        if strat == "defensive" and e["id"] == "p25_competitive": e["mod"] = .3
        if strat == "defensive" and e["id"] == "median": e["mod"] = 1.3
        if strat == "competitive" and e["id"] == "p25_competitive": e["mod"] = 1.4
        if tr["label"] == "falling":      # market is sliding: follow it down instead of anchoring on yesterday's median
            if e["id"] == "p25_competitive": e["mod"] *= 1.3
            if e["id"] == "median": e["mod"] *= .9
        elif tr["label"] == "rising":     # market is rising: do not undersell
            if e["id"] == "p25_competitive": e["mod"] *= .6
            if e["id"] == "median": e["mod"] *= 1.15
        e["w"] = e["base"] * e["gate"] * e["mod"]
    mods.append(dict(name="strategy", value=strat, note="volatility %s → %s" % (vol["label"], strat)))
    if tr["label"] in ("rising", "falling"): mods.append(dict(name="market-trend", value=tr["label"], note="market median %+.1f%% over the last %d runs" % (tr["pct"], tr.get("runs", 0))))
    if stale: mods.append(dict(name="stale-input", value=",".join(sorted(stale)), note="stale markets are down-weighted through the recency term of the weighted mean"))
    if fxi and fxi["linked"] and abs(fxi["factor"] - 1) > .005: mods.append(dict(name="dollar-linked-cost", value="x%.3f" % fxi["factor"], note="replacement cost = cost × (USD now ÷ USD when the cost was set)"))
    act = [e for e in est if e["w"] > 0]
    steps, price = [], None
    if act:
        price = sum(e["w"] * e["value"] for e in act) / sum(e["w"] for e in act)
        steps.append(dict(stage="aggregator", note="Σ w·v / Σ w over %d estimators" % len(act), value=price))
        ub = user_bias(prod["id"])
        if ub and abs(ub["bias"]) >= .005:
            price *= 1 + ub["bias"] * .5
            steps.append(dict(stage="user-learning", note="you changed %d of the last %d suggestions by a median %+.1f%% → half of that applied" % (ub["overrides"], ub["n"], ub["bias"] * 100), value=price))
            mods.append(dict(name="user-bias", value="%+.1f%%" % (ub["bias"] * 50), note="learned from your approvals / overrides"))
    hold = None
    if price is not None:
        if lo and hi and lo > hi: hold = "cost + minimum margin (%s) is above every clean market price (max %s)" % (fm(lo), fm(hi))
        if not hold:
            if lo and price < lo: price = lo; steps.append(dict(stage="constraint", note="raised to minimum allowed price (cost+%.1f%%%s)" % (mm, ", replacement cost" if fxi and fxi["factor"] != 1 else ""), value=price))
            if hi and price > hi: price = hi; steps.append(dict(stage="constraint", note="capped at highest clean market price", value=price))
        cur, mc = prod.get("price"), prod.get("max_change") or 10.0
        if cur:
            capd = min(max(price, cur * (1 - mc / 100)), cur * (1 + mc / 100))
            if capd != price: steps.append(dict(stage="guardrail", note="change vs current price limited to ±%.0f%%" % mc, value=capd)); price = capd
        r = round(price, 2)
        if r != price: steps.append(dict(stage="guardrail", note="rounded to 10,000 Toman", value=r))
        price = r
        if lo and price < lo - 1e-9 and not hold:   # the minimum-margin floor is a hard rule: guardrails may never undercut it
            price = math.ceil(lo * 100) / 100; steps.append(dict(stage="guardrail", note="change cap would break the minimum margin – floor wins", value=price))
        if hold: price = None
    needs = []
    if n < 5: needs.append("add data: only %d clean offers (need ≥5) – add manual offers or re-run" % n)
    if markets < 2: needs.append("only %d market(s) – need ≥2" % markets)
    if conf < 60: needs.append("confidence %.0f%% < 60%%" % conf)
    if stale: needs.append("stale markets: " + ", ".join(sorted(stale)))
    if any(r_.get("pending") for r_ in an["reports"]): needs.append("review flagged min/max prices (mark normal/abnormal)")
    if not cost: needs.append("set purchase cost for margin constraints")
    veto = "HOLD" if hold else "ACT" if (conf >= 60 and n >= 5 and markets >= 2 and price is not None) else "WAIT"
    # ---------- judge: scores the chosen price on the evidence, and offers alternatives ----------
    curve, scen, judge = [], [], None
    if n and med:
        def ev(p):
            below = sum(1 for q in ps if q < p * .999) / n
            w_ = _winp(p, clean, scale)
            return dict(price=p, vs_median=(p / med - 1) * 100, pct_cheaper=below * 100, win=w_,
                        mg_cost=(p - cost_eff) / cost_eff * 100 if cost_eff else None, mg_price=(p - cost_eff) / p * 100 if cost_eff else None,
                        raw=(p - cost_eff) * w_ if cost_eff else None, floor_ok=(p >= lo - 1e-9) if lo else True)
        top = max((ev(med * k / 100)["raw"] or 0) for k in range(85, 126)) if cost_eff else 0
        for k in range(85, 126):
            e = ev(med * k / 100); e["m"] = k / 100
            e["idx"] = round(min(100, max(0, e["raw"]) / top * 100), 1) if cost_eff and top > 0 else None
            e.pop("raw"); curve.append({a_: (round(b_, 4) if isinstance(b_, float) else b_) for a_, b_ in e.items()})
        q = lambda f: ps[min(n - 1, int(f * (n - 1) + .5))]
        def sc(name, p):
            e = ev(p); e["idx"] = round(min(100, max(0, e["raw"]) / top * 100), 1) if cost_eff and top > 0 else None; e.pop("raw")
            return dict(name=name, **{a_: (round(b_, 4) if isinstance(b_, float) else b_) for a_, b_ in e.items()})
        floor = lo or 0
        scen = [sc("aggressive", max(floor, q(.2)))]
        if price is not None: scen.append(sc("balanced", price))
        scen.append(sc("premium", max(floor, min(hi, q(.8)))))
        if best: scen.append(sc("profit_max", best))
        if price is not None:
            e = ev(price); chk = []
            def add(i, label, status, detail, w): chk.append(dict(id=i, label=label, status=status, detail=detail, weight=w))
            pb = e["pct_cheaper"] / 100
            add("position", "Market position", "ok" if .05 <= pb <= .55 else "bad" if pb > .8 else "warn",
                "cheaper than %.0f%% of clean offers (%d of %d priced below you)" % (100 - pb * 100, round(pb * n), n) if pb >= .05 else "cheapest in the market – margin may be left on the table", 2)
            gap = abs(e["vs_median"])
            add("gap", "Distance from market median", "ok" if gap <= 3 else "warn" if gap <= 8 else "bad", "%+.1f%% vs median %s" % (e["vs_median"], fm(med)), 1)
            if cost_eff:
                m_ = e["mg_cost"]
                add("margin", "Margin on cost", "ok" if m_ >= mm + 2 else "warn" if m_ >= mm - 1e-9 else "bad",
                    "%.1f%% on cost (%.1f%% of price), minimum %.1f%%%s" % (m_, e["mg_price"], mm, " · replacement cost ×%.3f" % fxi["factor"] if fxi and fxi["factor"] != 1 else ""), 2.5)
            else:
                add("margin", "Margin on cost", "warn", "purchase cost not set – margin cannot be checked", 2.5)
            if fxi:
                if fxi["linked"]:
                    f_ = abs(fxi["factor"] - 1) * 100
                    add("fx", "Dollar exposure", "ok" if f_ < 3 else "warn" if f_ < 8 else "bad", "cost follows the dollar: replacement cost %+.1f%% since the cost was set (USD 24h %s)" % ((fxi["factor"] - 1) * 100, "n/a" if fxi["ch24"] is None else "%+.1f%%" % fxi["ch24"]), 1)
                elif fxi["ch7"] is not None and abs(fxi["ch7"]) >= 3:
                    add("fx", "Dollar exposure", "warn", "dollar moved %+.1f%% in 7 days – if your purchase cost follows it, tick “Cost follows the dollar” in the product" % fxi["ch7"], 1)
                else:
                    add("fx", "Dollar exposure", "ok", "dollar is calm (7d %s)" % ("n/a" if fxi["ch7"] is None else "%+.1f%%" % fxi["ch7"]), .5)
            add("data", "Data reliability", "ok" if conf >= 75 else "warn" if conf >= 60 else "bad", "confidence %.0f%% · %d offers · %d markets" % (conf, n, markets), 2)
            add("volatility", "Market volatility", "ok" if vol["label"] == "Low" else "warn" if vol["label"] in ("Moderate", "n/a") else "bad", "%s%s" % (vol["label"], "" if vol["pct"] is None else " (%.1f%%)" % vol["pct"]), 1)
            vals = [e_["value"] for e_ in act if e_["id"] != "profit_optimal"]
            spread = (max(vals) - min(vals)) / med * 100 if len(vals) > 1 else 0
            loo = max((abs(st.median(ps[:i] + ps[i + 1:]) - med) / med * 100 for i in range(n)), default=0) if n >= 3 else 0
            sb = max(spread * .5, loo)
            add("stability", "Robustness", "ok" if sb <= 2 else "warn" if sb <= 5 else "bad", "estimators agree within %.1f%%; removing any single offer moves the median by ≤%.1f%%" % (spread, loo), 1.5)
            if tr["label"] != "n/a":
                bad_t = (tr["label"] == "falling" and e["vs_median"] > 2) or (tr["label"] == "rising" and e["vs_median"] < -2)
                add("trend", "Market trend", "warn" if bad_t else "ok", "market %s (%+.1f%%) – %s" % (tr["label"], tr["pct"], "price is on the wrong side of the move" if bad_t else "price is consistent with it"), 1)
            add("freshness", "Data freshness", "ok" if not stale else "warn", "all markets fresh" if not stale else "stale: " + ", ".join(sorted(stale)), 1)
            cur = prod.get("price")
            if cur: add("change", "Change vs current price", "ok" if abs(price / cur - 1) * 100 <= (prod.get("max_change") or 10) - .01 else "warn", "%+.1f%% vs your current price" % ((price / cur - 1) * 100), .5)
            pts = dict(ok=1.0, warn=.5, bad=0.0)
            score = round(100 * sum(c["weight"] * pts[c["status"]] for c in chk) / sum(c["weight"] for c in chk))
            grade = "A" if score >= 85 else "B" if score >= 70 else "C" if score >= 55 else "D"
            recs = []
            byid = {c["id"]: c for c in chk}
            ag = next((s_ for s_ in scen if s_["name"] == "aggressive"), None)
            if byid["position"]["status"] != "ok" and pb > .55 and ag and ag["floor_ok"] and ag["price"] < price: recs.append("You are above most competitors – the aggressive price %s would rank better while keeping the minimum margin." % fm(ag["price"]))
            if byid["position"]["status"] == "warn" and pb < .05: recs.append("You are the cheapest – test a price near the median %s to recover margin." % fm(med))
            if byid["margin"]["status"] == "bad": recs.append("Margin is below the minimum – the price floor is %s." % fm(lo))
            if best and abs(best / price - 1) > .02: recs.append("The profit-maximising price on the demand proxy is %s (%+.1f%% vs suggested)." % (fm(best), (best / price - 1) * 100))
            if fxi and not fxi["linked"] and fxi["ch7"] is not None and abs(fxi["ch7"]) >= 3 and cost: recs.append("Dollar moved %+.1f%% this week – mark the cost as dollar-linked to protect the margin." % fxi["ch7"])
            if conf < 75: recs.append("Add data (more markets / fresh runs) to raise confidence from %.0f%%." % conf)
            judge = dict(score=score, grade=grade, verdict={"A": "Strong", "B": "Acceptable", "C": "Weak", "D": "Poor"}[grade], checks=chk, recs=recs, model="P(win) = match-weighted share of offers priced above you (logistic smoothing, scale 1.2% of median); profit index = (price − cost) × P(win)")
    return dict(veto=veto, price=price, confidence=round(conf, 1), reasons=[hold] if hold else [x for x in needs if not x.startswith("set purchase")], needs=needs,
                context=dict(snapshot_ts=now, n_clean=n, markets=markets, cost=cost, cost_eff=cost_eff, current_price=prod.get("price"), min_margin=mm),
                gates=gates, estimators=[dict(id=e["id"], value=e["value"], base=e["base"], gate=round(e["gate"], 3), mod=round(e["mod"], 3), weight=round(e["w"], 4)) for e in est],
                modifiers=mods, steps=steps, range=dict(lo=lo, hi=hi), last_user=(db.decisions(prod["id"], 1) or [None])[0],
                judge=judge, scenarios=scen, curve=curve, fx=fxi, trend=tr, median=med)

# ---------------- main entry ----------------
def eligible(offers):
    """Pricing eligibility of annotated offers -> (clean, used_unverified). Single definition, also used by Data Audit."""
    cand = [o for o in offers if o.get("match") != "rejected" and not o["anomaly"]]
    clean = [o for o in cand if o.get("match") != "unverified"]
    if not clean and cand: return cand, True
    return clean, False

def analyze(pid, mi, offers, now=None):
    now = now or time.time()
    prod = next((p for p in db.products8() if p["id"] == pid), dict(id=pid, title="", cost=None, price=None))
    labels = db.labels(pid, mi)
    detect(offers, labels)
    clean, used_unv = eligible(offers)
    an = dict(used_unverified=used_unv, n_raw=len(offers))
    if not clean:
        an.update(stats=dict(n=0), methods=[], per_market=[], reports=[], margin=None)
    else:
        ms = methods(clean, now); by = {m["id"]: m["value"] for m in ms}
        s = sorted(clean, key=lambda o: o["price"])
        an["stats"] = dict(n=len(clean), min=_ref(s[0]), max=_ref(s[-1]), mean=by["mean"], median=by["median"], wmean=by["wmean"], tmean=by["tmean"])
        an["methods"], an["per_market"] = ms, per_market(clean)
        an["margin"] = margin(clean, prod.get("cost"))
        reports = []   # abnormal raw extremes: the detector replaces them, and asks the user to confirm
        raws = sorted([o for o in offers if o.get("match") not in ("rejected",)], key=lambda o: o["price"])
        for side, o in (("min", raws[0]), ("max", raws[-1])) if raws else ():
            if o.get("anomaly"):
                rep = s[0] if side == "min" else s[-1]
                reports.append(dict(side=side, offer=_ref(o), reason=o["anomaly_reason"], replacement=_ref(rep), pending=not any(l["key"] == o["key"] and l["url"] == o["url"] for l in labels)))
        an["reports"] = reports
    an["reports"] = an.get("reports", [])
    hist = clean_history(pid, mi, {o["key"] for o in offers})
    an["volatility"] = volatility(hist, clean)
    an["trend"] = trend(hist)
    an["freshness"] = freshness(offers, now)
    an["anomalies"] = [dict(_ref(o), reason=o["anomaly_reason"]) for o in offers if o.get("anomaly")]
    an["anom_k"] = anom_k()
    an["manual"] = db.manual(pid, mi)
    an["decision"] = decide(prod, clean, offers, an, an["freshness"], an["volatility"], now)
    return an

def events_for(pid, mi, prev, cur, an, title):
    """prev/cur: offer lists of two consecutive runs -> price-change / new-seller / anomaly / WAIT events."""
    def lo(offs):
        d = {}
        for o in offs:
            if o.get("match") in ("rejected",) or o.get("anomaly"): continue
            if o["key"] not in d or o["price"] < d[o["key"]]["price"]: d[o["key"]] = o
        return d
    if prev:
        detect(prev, db.labels(pid))
        a, b = lo(prev), lo(cur)
        for k, o in b.items():
            if k in a and a[k]["price"] > 0:
                ch = (o["price"] / a[k]["price"] - 1) * 100
                if abs(ch) >= 1: db.add_event(pid, mi, "price", "dn" if ch < 0 else "up", "%s: lowest price on %s %+.1f%% (%s → %s)" % (title, o["marketplace"], ch, fm(a[k]["price"]), fm(o["price"])))
        old = {(o["key"], o.get("seller")) for o in prev}
        for o in cur:
            if (o["key"], o.get("seller")) not in old and o.get("seller") and not o["seller"].endswith("(seller n/a)") and o["key"] != "manual":
                db.add_event(pid, mi, "seller", "wn", "%s: new seller on %s – %s (%s)" % (title, o["marketplace"], o["seller"], fm(o["price"])))
    for o in cur:
        if o.get("anomaly"): db.add_event(pid, mi, "anomaly", "dn", "%s: abnormal price on %s – %s (%s)" % (title, o["marketplace"], fm(o["price"]), o["anomaly_reason"]), 6 * 3600)
    d = an["decision"]
    if d["veto"] != "ACT": db.add_event(pid, mi, "wait", "wn", "%s: pricing is %s – %s" % (title, d["veto"], "; ".join(d["needs"][:3]) or "insufficient data"), 6 * 3600)
