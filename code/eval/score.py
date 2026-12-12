"""Gold scorer: compares a plan with sample_output.csv. Composite 0-100.

Weights: allocation 35, decision metrics 20, comparisons 15, evidence 15, creative 5, numeric fact recall 10.
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GOLD_PATH = ROOT / "dataset" / "sample_output.csv"
SMALL = {"case_31", "case_32", "case_33", "case_34", "case_35", "case_636", "case_637"}
W = {"alloc": 35, "metrics": 20, "comparisons": 15, "evidence": 15, "creative": 5, "facts": 10}


def load_gold() -> dict:
    with open(GOLD_PATH, encoding="utf-8") as f:
        out = {}
        for r in csv.DictReader(f):
            out[r["case_id"]] = {
                "allocations": json.loads(r["allocations_json"]), "unallocated_budget_usd": float(r["unallocated_budget_usd"]),
                "decision_metrics": json.loads(r["decision_metrics_json"]), "creative_recommendations": json.loads(r["creative_recommendations_json"]),
                "comparisons": json.loads(r["comparisons_json"]), "evidence_refs": json.loads(r["evidence_refs_json"]), "rationale": r["rationale"]}
        return out


def _close(a, b, rel=0.01, abs_=0.011):
    if a is None or b is None:
        return a is None and b is None
    try:
        a, b = float(a), float(b)
    except (TypeError, ValueError):
        return False
    return abs(a - b) <= max(abs_, rel * abs(b))


def _alloc_map(plan):
    m = {}
    for a in plan.get("allocations") or []:
        try:
            k = (a["ad_variant_id"], a["scope"]["scope_id"])
            m[k] = m.get(k, 0) + float(a["allocation_usd"])
        except (KeyError, TypeError, ValueError):
            continue
    return m


def score_alloc(plan, gold, budget):
    pm, gm = _alloc_map(plan), _alloc_map(gold)
    exact = set(pm) == set(gm) and all(_close(pm[k], gm[k], 0, 0.5) for k in gm) and _close(plan.get("unallocated_budget_usd"), gold["unallocated_budget_usd"], 0, 0.5)
    if not pm and not gm:
        f1 = 1.0
    else:
        tp = len(set(pm) & set(gm))
        prec = tp / len(pm) if pm else 0
        rec = tp / len(gm) if gm else 0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0
    keys = set(pm) | set(gm)
    l1 = sum(abs(pm.get(k, 0) - gm.get(k, 0)) for k in keys)
    l1 += abs(float(plan.get("unallocated_budget_usd") or 0) - gold["unallocated_budget_usd"])
    amt = 1.0 if budget <= 0 and l1 < 0.5 else max(0.0, 1 - l1 / (2 * budget)) if budget > 0 else 0.0
    un = 1.0 if _close(plan.get("unallocated_budget_usd"), gold["unallocated_budget_usd"], 0, 0.5) else 0.0
    return (0.4 * f1 + 0.4 * amt + 0.2 * un), exact


def score_metrics(plan, gold):
    gm = gold["decision_metrics"]
    if not gm:
        return 1.0
    ours = {}
    for m in plan.get("decision_metrics") or []:
        try:
            ours[(m["ad_variant_id"], m["scope"]["scope_id"])] = m
        except (KeyError, TypeError):
            continue
    tot = 0.0
    for g in gm:
        o = ours.get((g["ad_variant_id"], g["scope"]["scope_id"]))
        if not o or not isinstance(o.get("primary"), dict) or not isinstance(o.get("secondary"), dict):
            continue
        s = 0.0
        s += 0.35 * _close(o["primary"].get("value"), g["primary"]["value"])
        s += 0.25 * _close(o["secondary"].get("value"), g["secondary"]["value"])
        s += 0.25 * (o["secondary"].get("meets_limit") == g["secondary"]["meets_limit"])
        s += 0.15 * ((o["primary"].get("status") == g["primary"]["status"]) and (o["secondary"].get("status") == g["secondary"]["status"]))
        tot += s
    return tot / len(gm)


def score_comparisons(plan, gold):
    gc, pc = gold["comparisons"], [c for c in plan.get("comparisons") or [] if isinstance(c, dict)]
    if not gc:
        return 1.0 if not pc else 0.8
    tot = 0.0
    used = set()
    for g in gc:
        best = 0.0
        for i, c in enumerate(pc):
            if i in used or c.get("status") != g["status"]:
                continue
            s = 0.5
            if g["status"] == "analyzed" and c.get("comparison_id") != g["comparison_id"]:
                s = 0.2
            cost_keys = [k for k in ("estimated_cost_usd", "available_for_test_usd", "fits_budget", "fits_deadline") if k in g]
            if cost_keys:
                s += 0.5 * sum((c.get(k) == g[k]) if isinstance(g[k], bool) else _close(c.get(k), g[k], 0, 0.5) for k in cost_keys) / len(cost_keys)
            else:
                s += 0.5
            if s > best:
                best, bi = s, i
        if best:
            used.add(bi)
        tot += best
    extra = max(0, len(pc) - len(gc))
    return max(0.0, tot / len(gc) - 0.1 * extra)


def score_evidence(plan, gold):
    g = {e["source_id"] for e in gold["evidence_refs"]}
    p = {e.get("source_id") for e in plan.get("evidence_refs") or [] if isinstance(e, dict)}
    if not g:
        return 1.0
    rec = len(g & p) / len(g)
    prec = len(g & p) / len(p) if p else 0
    return 0.7 * rec + 0.3 * prec


def score_creative(plan, gold):
    gc, pc = gold["creative_recommendations"], [c for c in plan.get("creative_recommendations") or [] if isinstance(c, dict)]
    if not gc:
        return 1.0 if not pc else 0.8
    tot = 0.0
    for g in gc:
        best = 0.0
        for c in pc:
            s = 0.5 * (c.get("ad_variant_id") == g.get("ad_variant_id"))
            gr, cr = str(g.get("reference") or ""), str(c.get("reference") or "")
            gn, cn = set(re.findall(r"\d{2}:\d{2}", gr)), set(re.findall(r"\d{2}:\d{2}", cr))
            if gn:
                s += 0.5 * bool(gn & cn)
            else:
                s += 0.5 * bool(cr)
            best = max(best, s)
        tot += best
    return tot / len(gc)


def _nums(text):
    out = set()
    for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text or ""):
        n = n.replace(",", "")
        try:
            f = float(n)
        except ValueError:
            continue
        out.add(round(f, 2))
    return out


def score_facts(plan, gold):
    gtext = gold["rationale"] + " " + " ".join(str(c.get("finding", "")) + " " + str(c.get("decision_rule", "")) for c in gold["comparisons"])
    g = {n for n in _nums(gtext) if n >= 2 and n not in (2026,)}
    if not g:
        return 1.0
    p = _nums(json.dumps(plan, ensure_ascii=False))
    p |= {round(x, 1) for x in p} | {round(x) for x in p}
    return len([n for n in g if n in p or round(n, 1) in p]) / len(g)


def score_case(plan: dict | None, gold: dict, budget: float) -> dict:
    if not plan:
        return {"total": 0.0, "exact_alloc": False, **{k: 0.0 for k in W}}
    a, exact = score_alloc(plan, gold, budget)
    parts = {"alloc": a, "metrics": score_metrics(plan, gold), "comparisons": score_comparisons(plan, gold),
             "evidence": score_evidence(plan, gold), "creative": score_creative(plan, gold), "facts": score_facts(plan, gold)}
    total = sum(W[k] * v for k, v in parts.items())
    return {"total": round(total, 2), "exact_alloc": exact, **{k: round(v, 3) for k, v in parts.items()}}
