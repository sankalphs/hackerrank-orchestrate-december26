"""Deterministic plan verifier and schema validator.

Errors are hard violations (budget, eligibility, caps, schema, unknown or post-cutoff evidence).
Warnings are checks the agent must either fix or justify (ad limits, failing or pending secondaries,
metric values that do not match any visible record). The verifier never edits the plan.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache

from .data import CaseEnv, all_requests, tables

COLUMNS = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
           "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]
STATUSES = {"confirmed", "pending", "unavailable", "partial_window", "projected"}
TOL = 0.011


@lru_cache(maxsize=None)
def id_dates() -> dict:
    """source_id -> reported_on (None when the record has no publication date)."""
    t = tables()
    d = {}
    for s in t["scopes"]:
        d[s["scope_id"]] = None
    for x in t["deliveries"]:
        d[x["delivery_id"]] = x["delivery_date"]
    for x in t["outcomes"]:
        d[x["report_id"]] = x["reported_on"]
    for x in t["secondary"]:
        d[x["report_id"]] = x["reported_on"]
    for x in t["limits"]:
        d[x["limit_id"]] = x["reported_on"]
    for x in t["ads"]:
        d[x["ad_id"]] = None
        d[x["campaign_id"]] = None
    for x in t["ab"]:
        d[x["comparison_id"]] = min(d.get(x["comparison_id"]) or "9999", x["reported_on"])
        d[x["arm_id"]] = None
    for x in t["segments"]:
        d[x["segment_report_id"]] = x["reported_on"]
    for cid in all_requests():
        d[cid] = None
    return d


def _is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _list_of_dicts(name, v, errors):
    if not isinstance(v, list) or any(not isinstance(i, dict) for i in v):
        errors.append(f"{name} must be a JSON array of objects")
        return []
    return v


_NUM = r"\$?\s?(\d[\d,]*(?:\.\d+)?)"
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:,?\s+\d{4})?"
_DATE = rf"(?:\d{{4}}-\d{{2}}-\d{{2}}|{_MONTH})"
_PER_ARM = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)(?:\s+of\s+media)?\s*(?:-?\s*per[\s-]arm|\s+for\s+each\s+arm|\s+each\s+arm)", re.I)
_FEE = re.compile(r"one-time\s+\$\s?(\d[\d,]*(?:\.\d+)?)|\$\s?(\d[\d,]*(?:\.\d+)?)\s+(?:one-time\s+|setup\s+)+fee", re.I)
_RESULT_DATE = re.compile(rf"(?:result|readout|read-out)[^.]{{0,40}}?\b(?:by|before|on)\s+(?:the\s+)?{_DATE}|\bby\s+(?:the\s+)?{_DATE}\s+(?:readout|read-out|review|result)", re.I)


def request_test_terms(question: str) -> dict:
    """Test prices, one-time fees and a result date stated in the request text (none when absent)."""
    q = question or ""
    per_arm = sorted({float(m.group(1).replace(",", "")) for m in _PER_ARM.finditer(q)})
    fees = [float((m.group(1) or m.group(2)).replace(",", "")) for m in _FEE.finditer(q)]
    return {"per_arm": per_arm, "fees": fees, "result_date": bool(_RESULT_DATE.search(q))}


_STOP = {"the", "and", "for", "with", "ad", "ads", "its", "copy", "line", "text", "test", "this", "that", "video"}
_RESULT_FIG = re.compile(r"\$\s?\d|\d[\d,.]*\s*(?:%|percent)|\bper (?:qualifying |confirmed )?outcome|\bcost per\b|\bCPA\b|\d[\d,]*\s+(?:\w+\s+){0,2}(?:outcomes?|conversions?|orders?|sign-?ups?|purchases?|households?|units?|customers?|bookings?|enrollments?|installs?|leads?)\b", re.I)
_RESULT_CLAIM = re.compile(r"\b(?:delivered|produced|drove|driven|drives|generated|earned|converted|yielded|outperform\w*|beat|beats|versus|vs\.?|compared with|runner-up|won|wins|winning|led to|resulted in|responsible for|thanks to)\b", re.I)
_WEAK_CLAIM = re.compile(r"\b(?:than|because of|better|stronger|cheaper)\b", re.I)
_HYPOTHESIS = re.compile(r"\b(?:test whether|test if|hypothesis|could|might|may)\b", re.I)


def _words(s: str) -> set:
    return {w for w in re.findall(r"[a-z]+", (s or "").lower()) if len(w) > 2 and w not in _STOP}


def creative_credit_warnings(creatives: list, comps: list) -> list[str]:
    """A recommendation whose reason or reference credits an element with results needs an analyzed
    comparison in the plan that varies only that element."""
    analyzed = [c for c in comps if c.get("status") == "analyzed" and isinstance(c.get("varied"), list) and c["varied"]]
    out = []
    for cr in creatives:
        if cr.get("ad_variant_id") is None:
            continue
        text = f"{cr.get('reason') or ''} {cr.get('reference') or ''}"
        claim = _RESULT_CLAIM.search(text) or (_WEAK_CLAIM.search(text) and not _HYPOTHESIS.search(text))
        if not (_RESULT_FIG.search(text) and claim):
            continue
        el = _words(str(cr.get("element") or ""))
        # isolated: the element covers every item the comparison varied (one item, or a bundle credited as a bundle)
        if any(all(el & _words(str(v)) for v in c["varied"]) for c in analyzed):
            continue
        out.append(f"creative recommendation for {cr.get('ad_variant_id')} ({cr.get('element')}) credits the element with whole-ad results, "
                   "but no analyzed comparison in the plan varies only that element. Keep the full ad and word the element as a hypothesis "
                   "to test (with the element and a proposed comparison), or cite the analyzed comparison_id that isolates it.")
    return out


def test_cost_warnings(case: dict, comps: list, un) -> list[str]:
    """When the request states a test price, fee or result date, a proposed comparison needs the cost fields."""
    terms = request_test_terms(case.get("question", ""))
    priced = bool(terms["per_arm"] or terms["fees"])
    if not (priced or terms["result_date"]):
        return []
    out = []
    for c in comps:
        if c.get("status") != "proposed":
            continue
        need = ["estimated_cost_usd", "available_for_test_usd", "fits_budget"] + (["fits_deadline"] if terms["result_date"] else [])
        miss = [k for k in need if k not in c]
        if miss:
            out.append(f"proposed comparison {c.get('arms')} is missing {miss}; the request states "
                       + ", ".join(x for x, ok in (("a test price", terms["per_arm"]), ("a one-time fee", terms["fees"]), ("a result date", terms["result_date"])) if ok))
        cost, arms = c.get("estimated_cost_usd"), c.get("arms")
        if len(terms["per_arm"]) == 1 and _is_num(cost) and isinstance(arms, list) and arms:
            expect = terms["per_arm"][0] * len(arms) + sum(terms["fees"])
            if abs(cost - expect) > TOL:
                out.append(f"estimated_cost_usd {cost} != price per arm {terms['per_arm'][0]} x {len(arms)} arms + one-time fees {sum(terms['fees'])} = {round(expect, 2)}")
    return out


_CREATIVE_ASK = re.compile(r"\b(?:recommend|propose|suggest|write|draft|sketch|give|design|create|produce)\b[^.?!]{0,40}?\b(?:creative|edit|opening|headline|copy|sentence|cta|cut|image|still|shot|brief|variant|version|visual|line)s?\b"
                           r"|\bcreative (?:brief|recommendation|edit|change|idea)s?\b|\bnew (?:creative|cut|version|still|visual)s?\b", re.I)


def creative_missing_warnings(case: dict, creatives: list) -> list[str]:
    """The request asks for a creative recommendation, edit, brief or new creative, but none is given."""
    m = _CREATIVE_ASK.search(case.get("question") or "")
    if m and not creatives:
        return [f"the request asks for creative work (\"{m.group(0)}\") but creative_recommendations is empty; "
                "give the recommendation, worded as a hypothesis to test when no comparison isolates the element"]
    return []


def secondary_value_warnings(m: dict, cited: set, env: CaseEnv) -> list[str]:
    """P3: recompute a confirmed secondary value from the secondary reports cited in evidence_refs for this ad and scope.
    Accepts any single cited report, the pool of all cited reports, or the pool of the latest cited report per delivery
    (sum num / sum den x 100). Tolerance 0.01."""
    s = m.get("secondary") or {}
    v = s.get("value")
    scope = (m.get("scope") or {}).get("scope_id") if isinstance(m.get("scope"), dict) else None
    ad = m.get("ad_variant_id")
    if not (_is_num(v) and s.get("status") == "confirmed" and ad and scope):
        return []
    rows = [r for d in env.idx["del_by_scope"].get(scope, []) if d["ad_id"] == ad
            for r in env.idx["sec_by_del"].get(d["delivery_id"], [])
            if r["report_id"] in cited and r["metric"] == env.case["secondary_metric"] and env.visible(r["reported_on"])
            and r["numerator"] is not None and r["denominator"]]
    if not rows:
        return []
    cands = [100 * r["numerator"] / r["denominator"] for r in rows]
    latest: dict = {}
    for r in sorted(rows, key=lambda r: r["reported_on"]):
        latest[r["delivery_id"]] = r  # a later report of the same delivery supersedes the earlier one
    for pool in (rows, list(latest.values())):
        if len(pool) > 1:
            cands.append(100 * sum(r["numerator"] for r in pool) / sum(r["denominator"] for r in pool))
    if any(abs(float(v) - c) <= 0.01 + 1e-9 for c in cands):
        return []
    return [f"{ad}/{scope} secondary {s.get('name')} {v} differs from the cited report(s) "
            f"{[r['report_id'] for r in rows]} (numerator / denominator x 100 = {[round(c, 2) for c in cands]}); recompute it with calc"]


def verify(plan: dict, env: CaseEnv) -> dict:
    errors, warnings = [], []
    case = env.case
    budget = float(case["budget_usd"])
    idx = env.idx

    allocs = _list_of_dicts("allocations", plan.get("allocations"), errors)
    metrics = _list_of_dicts("decision_metrics", plan.get("decision_metrics"), errors)
    creatives = _list_of_dicts("creative_recommendations", plan.get("creative_recommendations"), errors)
    comps = _list_of_dicts("comparisons", plan.get("comparisons"), errors)
    evid = _list_of_dicts("evidence_refs", plan.get("evidence_refs"), errors)
    if not isinstance(plan.get("rationale"), str) or not plan.get("rationale", "").strip():
        errors.append("rationale must be a non-empty string")

    # ---- allocations ----
    total = 0.0
    per_scope: dict[str, float] = {}
    seen = set()
    for a in allocs:
        ad, scope, amt = a.get("ad_variant_id"), (a.get("scope") or {}).get("scope_id") if isinstance(a.get("scope"), dict) else None, a.get("allocation_usd")
        if not ad or not scope or not _is_num(amt):
            errors.append(f"allocation needs ad_variant_id, scope.scope_id and numeric allocation_usd: {a}")
            continue
        if amt <= 0:
            errors.append(f"allocation_usd must be > 0 (drop zero rows): {ad}/{scope}")
        if (ad, scope) in seen:
            errors.append(f"duplicate allocation row for {ad}/{scope}; merge it")
        seen.add((ad, scope))
        total += amt
        per_scope[scope] = per_scope.get(scope, 0) + amt
        adrow = idx["ad"].get(ad)
        if not adrow:
            errors.append(f"unknown ad {ad}")
        elif adrow["ad_source"] != "campaign" or adrow["campaign_id"] != case["campaign_id"]:
            errors.append(f"{ad} is not a client ad of {case['campaign_id']} (source={adrow['ad_source']}, campaign={adrow['campaign_id']})")
        s = idx["scope"].get(scope)
        if not s or s["case_id"] != env.case_id:
            errors.append(f"{scope} is not a scope of {env.case_id}")
            continue
        if not s["eligible"]:
            errors.append(f"{scope} is not eligible for {env.case_id}")
        # evidence for this ad in this scope
        dels = [d for d in idx["del_by_scope"].get(scope, []) if d["ad_id"] == ad and d["delivery_date"] <= env.as_of]
        if not dels:
            warnings.append(f"{ad} has no delivery in {scope} by as_of; justify funding it there or move the money")
        else:
            sec_ok = []
            for d in dels:
                rows = [r for r in idx["sec_by_del"].get(d["delivery_id"], []) if r["metric"] == case["secondary_metric"] and env.visible(r["reported_on"])]
                if not rows:
                    sec_ok.append(("missing", d["delivery_id"]))
                    continue
                last = sorted(rows, key=lambda r: r["reported_on"])[-1]
                if last["numerator"] is None or not last["denominator"]:
                    sec_ok.append(("pending/unavailable", last["report_id"]))
                else:
                    rate = 100 * last["numerator"] / last["denominator"]
                    sec_ok.append(("pass" if env._sec_eval(rate) else "fail", last["report_id"]))
            if not any(x[0] == "pass" for x in sec_ok):
                warnings.append(f"{ad} in {scope}: latest visible {case['secondary_metric']} is {sec_ok}; funding normally needs a settled pass")
        # ad limits
        lims = [l for l in tables()["limits"] if l["scope_id"] == scope and l["ad_id"] == ad and env.visible(l["reported_on"])]
        eff = [l for l in lims if l["effective_on"] <= env.deadline]
        # Hard cap from real limit records only (a row with a limit_id). Whichever row controls under rule 6 (signed vs
        # provisional, effective by the deadline), it is one of these rows, so booking above all of their caps exceeds the
        # controlling cap under every reading. Text elsewhere (notes, copy) never raises a cap. Narrower readings stay a warning.
        real = [l for l in eff if l.get("limit_id")]
        if real and all(l["max_spend_usd"] is not None for l in real) and amt > max(l["max_spend_usd"] for l in real) + TOL:
            caps = ", ".join("%s $%s" % (l["limit_id"], l["max_spend_usd"]) for l in real)
            errors.append(f"{ad}/{scope} ${amt} exceeds the cap of every ad limit record in force by the deadline "
                          f"({caps}); a cap stated only in text does not raise it")
        if eff:
            latest = sorted(eff, key=lambda l: (l["reported_on"], l["effective_on"]))[-1]
            if latest["max_spend_usd"] is not None and amt > latest["max_spend_usd"] + TOL:
                warnings.append(f"{ad}/{scope} ${amt} is above the latest visible ad limit {latest['limit_id']} (${latest['max_spend_usd']}: {latest['reason'][:90]}). Confirm which limit version controls.")
            if latest["max_spend_usd"] is not None and latest["max_spend_usd"] == 0:
                errors.append(f"{ad}/{scope} is funded but {latest['limit_id']} sets a zero cap")
    for scope, amt in per_scope.items():
        s = idx["scope"].get(scope)
        if s and s["max_spend_usd"] is not None and amt > s["max_spend_usd"] + TOL:
            errors.append(f"{scope} total ${amt} exceeds its scope cap ${s['max_spend_usd']} (ads share the cap)")
    if total > budget + TOL:
        errors.append(f"allocations sum ${total} exceeds budget ${budget}")
    un = plan.get("unallocated_budget_usd")
    if not _is_num(un):
        errors.append("unallocated_budget_usd must be a number")
    elif abs(un - (budget - total)) > TOL:
        errors.append(f"unallocated_budget_usd {un} != budget {budget} - allocations {round(total, 2)} = {round(budget - total, 2)} (rollout only; test costs do not reduce it)")

    # ---- decision metrics ----
    cited = {e.get("source_id") for e in evid if isinstance(e, dict)}
    for m in metrics:
        if isinstance(m.get("secondary"), dict):
            warnings.extend(secondary_value_warnings(m, cited, env))
        p, s = m.get("primary"), m.get("secondary")
        if not isinstance(p, dict) or not isinstance(s, dict):
            errors.append(f"decision metric needs primary and secondary objects: {str(m)[:120]}")
            continue
        for part, name in ((p, "primary"), (s, "secondary")):
            for k in ("name", "value", "unit", "status"):
                if k not in part:
                    errors.append(f"decision metric {m.get('ad_variant_id')} {name} missing '{k}'")
            if part.get("status") not in STATUSES:
                errors.append(f"decision metric {m.get('ad_variant_id')} {name}.status '{part.get('status')}' not in {sorted(STATUSES)}")
        for k in ("operator", "limit", "meets_limit"):
            if k not in s:
                errors.append(f"decision metric {m.get('ad_variant_id')} secondary missing '{k}'")
        if s.get("operator") and s.get("operator") != case["secondary_operator"]:
            errors.append(f"secondary operator {s.get('operator')} != request operator {case['secondary_operator']}")
        if _is_num(s.get("limit")) and abs(float(s["limit"]) - float(case["secondary_limit_pct"])) > 1e-6:
            errors.append(f"secondary limit {s.get('limit')} != request limit {case['secondary_limit_pct']}")
        v = s.get("value")
        if _is_num(v) and s.get("status") == "confirmed":
            expect = env._sec_eval(float(v))
            if s.get("meets_limit") is not expect:
                warnings.append(f"{m.get('ad_variant_id')}/{(m.get('scope') or {}).get('scope_id')}: secondary {v} {case['secondary_operator']} {case['secondary_limit_pct']} implies meets_limit={expect}")
        if v is None and s.get("meets_limit") not in (None,):
            if s.get("status") in ("pending", "unavailable"):
                warnings.append(f"{m.get('ad_variant_id')}: secondary value null but meets_limit set; use null unless a stated bound establishes it")
        # primary recompute for cost_per_outcome
        ad, scope = m.get("ad_variant_id"), (m.get("scope") or {}).get("scope_id") if isinstance(m.get("scope"), dict) else None
        if p.get("name") == "cost_per_outcome" and _is_num(p.get("value")) and p.get("status") == "confirmed" and ad and scope:
            dels = [d for d in idx["del_by_scope"].get(scope, []) if d["ad_id"] == ad]
            cands = []
            for d in dels:
                for o in idx["out_by_del"].get(d["delivery_id"], []):
                    if o["event"] == case["success_event"] and o["stage"] == "outcome" and o["count"] and env.visible(o["reported_on"]):
                        cands.append(d["spend_usd"] / o["count"])
            if dels and len(dels) > 1:
                tot_s = sum(d["spend_usd"] for d in dels)
                cnt = []
                for d in dels:
                    rows = [o for o in idx["out_by_del"].get(d["delivery_id"], []) if o["event"] == case["success_event"] and o["stage"] == "outcome" and o["count"] is not None and env.visible(o["reported_on"])]
                    if rows:
                        cnt.append(sorted(rows, key=lambda o: o["reported_on"])[-1]["count"])
                if cnt and sum(cnt):
                    cands.append(tot_s / sum(cnt))
            if cands and not any(abs(p["value"] - c) <= max(0.011, 0.01 * c) for c in cands):
                warnings.append(f"{ad}/{scope} primary cost_per_outcome {p['value']} matches no visible record (candidates {[round(c, 2) for c in cands]})")

        # contract: a zero denominator gives no usable value (status unavailable, value null)
        if m.get("qualifying_outcomes") == 0 and p.get("name") == "cost_per_outcome" and _is_num(p.get("value")):
            warnings.append(f"{ad}/{scope}: qualifying_outcomes is 0, so cost_per_outcome has no usable value (null, status unavailable)")
        for part, name in ((p, "primary"), (s, "secondary")):
            if part.get("status") == "confirmed" and part.get("value") is None:
                warnings.append(f"{ad}/{scope} {name}: status confirmed but value null; a value you cannot report is pending or unavailable")

    # contract: each funded placement needs its decision metric row
    have = {(m.get("ad_variant_id"), (m.get("scope") or {}).get("scope_id")) for m in metrics if isinstance(m.get("scope"), dict)}
    for a in allocs:
        key = (a.get("ad_variant_id"), (a.get("scope") or {}).get("scope_id") if isinstance(a.get("scope"), dict) else None)
        if key not in have:
            warnings.append(f"{key[0]}/{key[1]} is funded but has no decision_metrics row")

    # client-facing text must not mention internal machinery
    texts = [plan.get("rationale") or ""] + [str(c.get("finding") or "") for c in comps if isinstance(c, dict)] + [str(e.get("detail") or "") for e in evid if isinstance(e, dict)]
    bad = sorted({w.lower() for t in texts for w in re.findall(r"\b(?:verifier|check_plan|submit_plan|rule-based screen|resubmit\w*|tripwire)\b", t, re.I)})
    if bad:
        warnings.append(f"client-facing text mentions internal process words {bad}; describe the evidence instead")

    # ---- comparisons ----
    for c in comps:
        st = c.get("status")
        if st not in ("analyzed", "proposed"):
            errors.append(f"comparison status must be 'analyzed' or 'proposed', got {st}")
        for k in ("arms", "varied", "held_fixed"):
            if not isinstance(c.get(k), list) or not all(isinstance(x, str) for x in c.get(k) or []):
                errors.append(f"comparison {c.get('comparison_id')} '{k}' must be a list of strings")
        if st == "proposed":
            if c.get("comparison_id") is not None:
                errors.append("proposed comparison must have comparison_id null")
            if not c.get("decision_rule"):
                errors.append("proposed comparison needs a decision_rule")
        if st == "analyzed":
            cid = c.get("comparison_id")
            dates = id_dates()
            if cid not in dates:
                errors.append(f"analyzed comparison_id {cid} does not exist")
            elif dates[cid] and dates[cid] > env.as_of:
                errors.append(f"analyzed comparison {cid} is reported after as_of")
            if not c.get("finding"):
                errors.append(f"analyzed comparison {cid} needs a finding")
        if _is_num(c.get("estimated_cost_usd")) and _is_num(c.get("available_for_test_usd")) and isinstance(c.get("fits_budget"), bool):
            if c["fits_budget"] != (c["estimated_cost_usd"] <= c["available_for_test_usd"] + TOL):
                errors.append(f"fits_budget={c['fits_budget']} contradicts estimated_cost_usd {c['estimated_cost_usd']} vs available_for_test_usd {c['available_for_test_usd']}")
        if _is_num(c.get("available_for_test_usd")) and _is_num(un):
            if abs(c["available_for_test_usd"] - un) > TOL:
                warnings.append(f"available_for_test_usd {c['available_for_test_usd']} differs from the post-rollout balance {un}; explain if a stated rule changes it")
    warnings.extend(test_cost_warnings(case, comps, un))
    warnings.extend(creative_credit_warnings(creatives, comps))
    warnings.extend(creative_missing_warnings(case, creatives))

    # ---- creative recs ----
    for cr in creatives:
        for k in ("ad_variant_id", "element", "proposed_change"):
            if k not in cr:
                errors.append(f"creative recommendation missing '{k}'")

    # ---- evidence ----
    dates = id_dates()
    for e in evid:
        sid = e.get("source_id")
        if not sid or "detail" not in e:
            errors.append(f"evidence ref needs source_id and detail: {e}")
            continue
        if sid not in dates:
            errors.append(f"evidence source_id {sid} does not exist")
        elif dates[sid] and dates[sid] > env.as_of:
            errors.append(f"evidence {sid} was published {dates[sid]}, after as_of {env.as_of}")
    if not evid:
        warnings.append("no evidence_refs; cite the case, scopes, reports and limits you used")
    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "allocated_total": round(total, 2), "budget": budget}
