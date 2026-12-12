"""Ablation 4(d)/Phase 3: TypeSafe Jev (System One decision model) in two roles.

A. Decider: per eligible scope, Jev picks the ad to fund (or none) from the scope's evidence. Compared with the gold
   allocation on the 37 samples (and with the greedy baseline on the same labels).
B. Escalation router: Jev answers "is this plan's allocation correct?" for sample plans from earlier ablation runs.
   Labels come from the gold (exact allocation). Reported as AUROC and the best-threshold recall of wrong plans.

Usage: python -m eval.jev_exp
"""
from __future__ import annotations

import json
import random
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from agent.data import CaseEnv, all_requests, dumps
from agent.llm import Ledger, jev_decide
from agent.loop import evidence_pack
from baselines.greedy import solve
from eval.ablate import RUNS, sample_cases
from eval.score import load_gold, score_case

OUT = RUNS / "x_jev"


def scope_evidence(env: CaseEnv, scope: dict, case: dict) -> dict:
    perf = env.query_performance([scope["scope_id"]], None)
    lim = env.get_limits()
    return {"request": {k: case[k] for k in ("question", "objective", "success_event", "secondary_metric", "secondary_operator",
                                             "secondary_limit_pct", "outcome_value_usd", "incentive_cost_usd", "as_of", "decision_deadline")},
            "scope": scope, "performance": perf,
            "limits": [x for x in (lim.get("ad_limits") or []) if x.get("scope_id") == scope["scope_id"]]}


def top_ad(allocs, scope_id):
    xs = [a for a in allocs or [] if (a.get("scope") or {}).get("scope_id") == scope_id]
    return max(xs, key=lambda a: float(a.get("allocation_usd") or 0))["ad_variant_id"] if xs else "none"


def exp_decider(ledger, workers=8):
    R, G = all_requests(), load_gold()
    jobs = []
    for c in sample_cases():
        env = CaseEnv(R[c])
        for s in env.list_scopes().get("scopes", []):
            if s.get("eligible") and s.get("case_id", c) == c:
                ads = sorted({d["ad_id"] for d in env.query_performance([s["scope_id"]], None)["deliveries"] if d.get("ad_source") == "campaign"})
                if ads:
                    jobs.append((c, s, ads))

    def one(job):
        c, s, ads = job
        env = CaseEnv(R[c])
        q = {"fund": {"type": "choice", "instructions": "Which client ad should get this scope's budget today? Fund only an ad whose primary outcome evidence is best and whose latest settled secondary report meets the request limit; answer none if no ad qualifies.",
                      "criteria": {**{a: f"Fund {a}" for a in ads}, "none": "Fund no ad in this scope"}}}
        j = jev_decide(scope_evidence(env, s, R[c]), q, ledger=ledger, case_id=c, tag="jev_decider")
        ans = j["answers"]["fund"]
        return {"case_id": c, "scope_id": s["scope_id"], "options": ads, "jev": ans["choice"], "conf": ans.get("confidence"),
                "gold": top_ad(G[c]["allocations"], s["scope_id"]), "greedy": top_ad(solve(R[c])["allocations"], s["scope_id"])}

    with ThreadPoolExecutor(workers) as ex:
        rows = list(ex.map(one, jobs))
    n = len(rows)
    return {"n_scopes": n, "jev_acc": round(sum(r["jev"] == r["gold"] for r in rows) / n, 3),
            "greedy_acc": round(sum(r["greedy"] == r["gold"] for r in rows) / n, 3),
            "majority_none_acc": round(sum(r["gold"] == "none" for r in rows) / n, 3), "rows": rows}


def auroc(pos, neg):
    if not pos or not neg:
        return None
    wins = sum((p > q) + 0.5 * (p == q) for p in pos for q in neg)
    return round(wins / (len(pos) * len(neg)), 3)


def exp_router(ledger, workers=8, n_correct=40, seed=0):
    R, G = all_requests(), load_gold()
    wrong, right = [], []
    for d in sorted(RUNS.iterdir()):
        if d.name.endswith(("_dev", "_whatif")) or d.name.startswith(("x_vote", "x_jev")) or not (d / "results.jsonl").exists():
            continue
        for line in open(d / "results.jsonl", encoding="utf-8"):
            r = json.loads(line)
            c = r["case_id"]
            if c not in G or not r.get("plan"):
                continue
            ok = score_case(r["plan"], G[c], float(R[c]["budget_usd"]))["exact_alloc"]
            (right if ok else wrong).append((d.name, c, r["plan"]))
    random.Random(seed).shuffle(right)
    pool = [(x, 0) for x in wrong] + [(x, 1) for x in right[:n_correct]]

    def one(item):
        (run, c, plan), label = item
        state = {"evidence": json.loads(evidence_pack(CaseEnv(R[c]))), "plan": {k: plan.get(k) for k in ("allocations", "unallocated_budget_usd", "rationale")}}
        q = {"correct": {"type": "noul", "instructions": "Is this plan's allocation correct for the request: right ads, right scopes and right dollar amounts given caps, limits, the secondary limit and the cutoff?"}}
        j = jev_decide(dumps(state)[:600000], q, ledger=ledger, case_id=c, tag="jev_router")
        return {"run": run, "case_id": c, "label": label, "p_correct": j["answers"]["correct"]["noul"]}

    with ThreadPoolExecutor(workers) as ex:
        rows = list(ex.map(one, pool))
    pos = [1 - r["p_correct"] for r in rows if r["label"] == 0]  # score = p(wrong)
    neg = [1 - r["p_correct"] for r in rows if r["label"] == 1]
    flagged = lambda t: [r for r in rows if 1 - r["p_correct"] >= t]  # noqa: E731
    th = sorted({round(1 - r["p_correct"], 3) for r in rows})
    best = max(th, key=lambda t: sum(r["label"] == 0 for r in flagged(t)) / max(1, len(pos)) - sum(r["label"] == 1 for r in flagged(t)) / max(1, len(neg))) if th else None
    fl = flagged(best) if best is not None else []
    return {"n_wrong": len(pos), "n_right": len(neg), "auroc": auroc(pos, neg), "best_threshold": best,
            "recall_wrong": round(sum(r["label"] == 0 for r in fl) / max(1, len(pos)), 3),
            "false_flag_rate": round(sum(r["label"] == 1 for r in fl) / max(1, len(neg)), 3), "rows": rows}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(OUT / "ledger.jsonl")
    a = exp_decider(ledger)
    print(json.dumps({k: v for k, v in a.items() if k != "rows"}), flush=True)
    b = exp_router(ledger)
    print(json.dumps({k: v for k, v in b.items() if k != "rows"}), flush=True)
    led = [json.loads(l) for l in open(OUT / "ledger.jsonl", encoding="utf-8")]
    cost = {"calls": len(led), "tokens_in": sum(x["prompt_tokens"] for x in led), "cost_usd": round(sum(x["cost_usd"] for x in led), 4),
            "mean_latency_s": round(sum(x["latency_s"] for x in led) / max(1, len(led)), 2)}
    print(json.dumps(cost))
    (OUT / "jev_summary.json").write_text(json.dumps({"decider": a, "router": b, "cost": cost}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
