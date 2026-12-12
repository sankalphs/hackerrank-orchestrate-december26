"""Reference-free check of variants on the 30-case scored dev slice.

The scored set has no gold, so each plan gets the verifier, a "cited but not retrieved" check and an
LLM judge (SubQ). Allocation agreement with the greedy baseline is reported as a weak signal only:
greedy does not read request-specific rules (account notes, blocks, minimum counts).

Usage: python -m eval.devjudge base hybrid x_tripwire deterministic --base muse --workers 8
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from agent.data import all_requests
from baselines.greedy import solve
from eval.ablate import RUNS, VARIANTS, run_variant, set_base
from eval.report import evaluate

HERE = Path(__file__).resolve().parent.parent
DATASET = HERE.parent / "dataset"


def alloc_key(plan):
    if not plan:
        return None
    return sorted((a.get("ad_variant_id"), (a.get("scope") or {}).get("scope_id"), round(float(a.get("allocation_usd") or 0)))
                  for a in plan.get("allocations") or [])


def summarize_dev(name: str, cases: list[str]) -> dict:
    out = RUNS / name
    rows = [json.loads(l) for l in open(out / "judgements.jsonl", encoding="utf-8")]
    rows = [r for r in rows if r["case_id"] in set(cases)]
    R = all_requests()
    led = [json.loads(l) for l in open(out / "ledger.jsonl", encoding="utf-8")] if (out / "ledger.jsonl").exists() else []
    led = [l for l in led if l["case_id"] in set(cases)]
    agent = [l for l in led if l.get("tag") != "judge"]
    judge = [l for l in led if l.get("tag") == "judge"]
    agree = 0
    for r in rows:
        g = solve(R[r["case_id"]])
        agree += alloc_key({"allocations": r.get("allocations")}) == alloc_key(g)
    n = len(rows)
    mean = lambda k: round(sum(float(r["judge"].get(k) or 0) for r in rows) / n, 2) if n else None  # noqa: E731
    return {
        "variant": name, "n": n,
        "PASS": sum(r["verdict"] == "PASS" for r in rows), "REVIEW": sum(r["verdict"] == "REVIEW" for r in rows),
        "FAIL": sum(r["verdict"] == "FAIL" for r in rows),
        "judge_evidence": mean("evidence"), "judge_reasoning": mean("reasoning"), "judge_decision": mean("decision"),
        "hard_error_cases": sum(1 for r in rows if r["checks"].get("errors")),
        "warnings_per_case": round(sum(len(r["checks"].get("warnings") or []) for r in rows) / n, 2) if n else None,
        "agree_greedy": agree,
        "agent_cost_usd": round(sum(l["cost_usd"] for l in agent), 4),
        "agent_tokens_in": sum(l["prompt_tokens"] for l in agent), "agent_tokens_out": sum(l["completion_tokens"] for l in agent),
        "judge_cost_usd": round(sum(l["cost_usd"] for l in judge), 4),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("variants", nargs="+")
    ap.add_argument("--base", default="muse")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--tag", default="_dev")
    a = ap.parse_args()
    set_base(a.base)
    cases = (RUNS.parent / "devslice.txt").read_text(encoding="utf-8").replace(",", " ").split()
    for v in a.variants:
        run_variant(v, cases, a.workers, tag=a.tag)
        evaluate(RUNS / (v + a.tag), "subq", a.workers, DATASET / "marketing_requests.csv", only_run=True)
        s = summarize_dev(v + a.tag, cases)
        (RUNS / (v + a.tag) / "dev_summary.json").write_text(json.dumps(s, indent=1), encoding="utf-8")
        print(json.dumps(s), flush=True)


if __name__ == "__main__":
    main()
