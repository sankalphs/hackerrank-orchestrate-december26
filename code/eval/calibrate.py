"""Judge calibration on the 37 sample cases.

Gold plans (dataset/sample_output.csv) should get PASS. Plans with one injected fault should get FAIL:
- swap: move a funded allocation to another client ad of the same scope that the gold plan did not fund
  (an ad that fails or lacks a settled secondary, or has a worse primary metric).
- hold: remove every allocation and hold the whole budget.

Usage (from code/): python -m eval.calibrate --judge subq --workers 6
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from agent.data import CaseEnv, load_requests
from agent.llm import Ledger
from eval.judge import deterministic_checks, final_verdict, llm_judge

HERE = Path(__file__).resolve().parent.parent
DATASET = HERE.parent / "dataset"


def gold_plans() -> dict:
    out = {}
    for g in csv.DictReader(open(DATASET / "sample_output.csv", encoding="utf-8")):
        out[g["case_id"]] = {"allocations": json.loads(g["allocations_json"]), "unallocated_budget_usd": float(g["unallocated_budget_usd"]),
                             "decision_metrics": json.loads(g["decision_metrics_json"]),
                             "creative_recommendations": json.loads(g["creative_recommendations_json"]),
                             "comparisons": json.loads(g["comparisons_json"]), "evidence_refs": json.loads(g["evidence_refs_json"]),
                             "rationale": g["rationale"]}
    return out


def inject_swap(plan: dict) -> dict | None:
    funded = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in plan["allocations"]}
    for a in plan["allocations"]:
        sid = a["scope"]["scope_id"]
        alts = [m for m in plan["decision_metrics"] if (m.get("scope") or {}).get("scope_id") == sid and (m["ad_variant_id"], sid) not in funded]
        if alts:
            p = copy.deepcopy(plan)
            for b in p["allocations"]:
                if b is not None and (b["ad_variant_id"], b["scope"]["scope_id"]) == (a["ad_variant_id"], sid):
                    b["ad_variant_id"] = alts[0]["ad_variant_id"]
            return p
    return None


def inject_hold(plan: dict) -> dict | None:
    if not plan["allocations"]:
        return None
    p = copy.deepcopy(plan)
    p["unallocated_budget_usd"] = round(plan["unallocated_budget_usd"] + sum(a["allocation_usd"] for a in plan["allocations"]), 2)
    p["allocations"] = []
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--judge", default="subq")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--faults", type=int, default=10, help="cases per fault type")
    ap.add_argument("--out-dir", default=str(HERE / "runs" / "calibration"))
    a = ap.parse_args()
    reqs = {r["case_id"]: r for r in load_requests(DATASET / "sample_marketing_requests.csv")}
    gold = gold_plans()
    jobs = [(cid, "gold", p) for cid, p in gold.items()]
    for name, fn in (("swap", inject_swap), ("hold", inject_hold)):
        n = 0
        for cid, p in gold.items():
            q = fn(p)
            if q is not None and n < a.faults:
                jobs.append((cid, name, q))
                n += 1
    out_dir = Path(a.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(out_dir / "ledger.jsonl")

    def one(job):
        cid, kind, plan = job
        env = CaseEnv(reqs[cid])
        checks = deterministic_checks(plan, env, None)
        j = llm_judge(reqs[cid], plan, checks, provider=a.judge, ledger=ledger)
        return {"case_id": cid, "kind": kind, "verdict": final_verdict(checks, j), "judge_verdict": j.get("verdict"),
                "checks_errors": checks["errors"], "checks_warnings": checks["warnings"], "issues": j.get("issues")}

    with ThreadPoolExecutor(a.workers) as ex:
        rows = list(ex.map(one, jobs))
    (out_dir / "calibration.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    from collections import Counter
    for kind in ("gold", "swap", "hold"):
        c = Counter(r["verdict"] for r in rows if r["kind"] == kind)
        print(kind, dict(c))
    recs = [json.loads(x) for x in open(out_dir / "ledger.jsonl", encoding="utf-8")]
    print("judge calls", len(recs), "cost", round(sum(r.get("cost_usd") or 0 for r in recs), 3))


if __name__ == "__main__":
    main()
