"""Fully deterministic greedy solver.

Used ONLY as an ablation baseline, as the seed for the hybrid arm and as the tripwire check.
It never writes the submitted output.
"""
from __future__ import annotations

from agent.data import CaseEnv


def _latest(rows):
    return sorted(rows, key=lambda r: r["reported_on"])[-1] if rows else None


def ad_stats(env: CaseEnv, scope_id: str):
    case = env.case
    idx = env.idx
    stats = {}
    for d in idx["del_by_scope"].get(scope_id, []):
        if d["delivery_date"] > env.as_of:
            continue
        ad = idx["ad"].get(d["ad_id"])
        if not ad or ad["ad_source"] != "campaign":
            continue
        outs = [o for o in idx["out_by_del"].get(d["delivery_id"], []) if o["event"] == case["success_event"] and o["stage"] == "outcome" and env.visible(o["reported_on"])]
        outs = [o for o in outs if not (o["measurement_definition"] or "").lower().startswith("planning")]
        o = _latest(outs)
        secs = [s for s in idx["sec_by_del"].get(d["delivery_id"], []) if s["metric"] == case["secondary_metric"] and env.visible(s["reported_on"])]
        s = _latest(secs)
        st = stats.setdefault(d["ad_id"], {"spend": 0.0, "outcomes": 0, "o_ids": [], "s_ids": [], "num": 0, "den": 0, "sec_status": "confirmed", "deliveries": []})
        st["spend"] += d["spend_usd"]
        st["deliveries"].append(d["delivery_id"])
        if o and o["count"] is not None:
            st["outcomes"] += o["count"]
            st["o_ids"].append(o["report_id"])
        else:
            st["outcomes_missing"] = True
        if s and s["numerator"] is not None and s["denominator"]:
            st["num"] += s["numerator"]
            st["den"] += s["denominator"]
            st["s_ids"].append(s["report_id"])
        else:
            st["sec_status"] = "pending" if (s and s["settles_on"]) else "unavailable"
            if s:
                st["s_ids"].append(s["report_id"])
                st["settles_on"] = s["settles_on"]
    for ad, st in stats.items():
        st["rate"] = round(100 * st["num"] / st["den"], 2) if st["den"] and st["sec_status"] == "confirmed" else None
        st["pass"] = st["rate"] is not None and env._sec_eval(100 * st["num"] / st["den"])
        obj = case["objective"]
        if obj == "net_value" and case.get("outcome_value_usd"):
            val = float(case["outcome_value_usd"]) - float(case.get("incentive_cost_usd") or 0)
            st["primary"] = round(st["outcomes"] * val - st["spend"], 2)
            st["score"] = st["primary"] / st["spend"] if st["spend"] else 0
            st["pname"], st["unit"] = "net_value", "USD"
        elif obj == "max_confirmed_outcomes":
            st["primary"] = st["outcomes"]
            st["score"] = st["outcomes"] / st["spend"] if st["spend"] else 0
            st["pname"], st["unit"] = "max_confirmed_outcomes", "outcomes"
        else:
            st["primary"] = round(st["spend"] / st["outcomes"], 2) if st["outcomes"] else None
            st["score"] = -(st["spend"] / st["outcomes"]) if st["outcomes"] else -1e9
            st["pname"], st["unit"] = "cost_per_outcome", "USD"
    return stats


def ad_limit(env: CaseEnv, scope_id, ad_id):
    lims = [l for l in env.t["limits"] if l["scope_id"] == scope_id and l["ad_id"] == ad_id and env.visible(l["reported_on"]) and l["effective_on"] <= env.deadline]
    if not lims:
        return None, None
    signed = [l for l in lims if "signed" in l["reason"].lower()]
    pick = sorted(signed or lims, key=lambda l: l["reported_on"])[-1]
    return pick["max_spend_usd"], pick["limit_id"]


def solve(case: dict) -> dict:
    env = CaseEnv(case)
    budget = float(case["budget_usd"])
    scopes = [s for s in env.scopes if s["eligible"] and (s["max_spend_usd"] or 0) > 0]
    plans, metrics, evidence = [], [], [{"source_id": case["case_id"], "detail": f"budget ${budget:g}, {case['secondary_metric']} {case['secondary_operator']} {case['secondary_limit_pct']}%"}]
    per_scope = []
    for s in scopes:
        st = ad_stats(env, s["scope_id"])
        for ad, x in st.items():
            metrics.append({"ad_variant_id": ad, "scope": {"scope_id": s["scope_id"]}, "spend_usd": x["spend"], "qualifying_outcomes": x["outcomes"],
                            "primary": {"name": x["pname"], "value": x["primary"], "unit": x["unit"], "status": "confirmed"},
                            "secondary": {"name": case["secondary_metric"], "value": x["rate"], "unit": "percent", "status": x["sec_status"],
                                          "operator": case["secondary_operator"], "limit": float(case["secondary_limit_pct"]), "meets_limit": x["pass"] if x["rate"] is not None else None}})
            for rid in x["o_ids"] + x["s_ids"]:
                evidence.append({"source_id": rid, "detail": f"{ad} in {s['scope_id']}"})
        ok = sorted([(ad, x) for ad, x in st.items() if x["pass"] and x["outcomes"]], key=lambda t: -t[1]["score"])
        if ok:
            per_scope.append((ok[0][1]["score"], s, ok))
    remaining = budget
    for _, s, ok in sorted(per_scope, key=lambda t: -t[0]):
        room = float(s["max_spend_usd"])
        evidence.append({"source_id": s["scope_id"], "detail": f"eligible, cap ${room:g}"})
        for ad, x in ok:
            if room <= 0 or remaining <= 0:
                break
            lim, lid = ad_limit(env, s["scope_id"], ad)
            amt = min(room, remaining, lim if lim is not None else 1e9)
            if amt <= 0:
                continue
            if lid:
                evidence.append({"source_id": lid, "detail": f"{ad} limit ${lim:g}"})
            plans.append({"ad_variant_id": ad, "scope": {"scope_id": s["scope_id"]}, "allocation_usd": round(amt, 2)})
            room -= amt
            remaining -= amt
    total = sum(p["allocation_usd"] for p in plans)
    rationale = "Funded the best ad that passes the secondary limit in each eligible scope, up to the scope and ad caps." if plans else "No eligible ad passes the secondary limit with settled evidence; hold the budget."
    return {"allocations": plans, "unallocated_budget_usd": round(budget - total, 2), "decision_metrics": metrics,
            "creative_recommendations": [], "comparisons": [], "evidence_refs": evidence, "rationale": rationale}
