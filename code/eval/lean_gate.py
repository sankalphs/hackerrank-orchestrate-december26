"""Cost gate: v2 ("final") vs "lean" on the 37 samples and the lean72 slice. No model calls.

Usage (from code/): python -m eval.lean_gate [--v2 runs/final --v2-samples runs/reg_samples --lean runs/lean_slice --lean-samples runs/lean_samples]
"""
from __future__ import annotations

import argparse
import json
import statistics as st
from collections import Counter, defaultdict
from pathlib import Path

from agent.data import all_requests
from eval.gate import load_jsonl, slice_ids
from eval.score import _alloc_map, load_gold, score_case

OPTIONAL = {"inspect_creative", "get_video_segments", "get_peer_ads", "get_delivery", "calc"}


def usage(run: Path, cases: set) -> dict:
    per = defaultdict(lambda: [0, 0, 0.0])
    for line in open(run / "ledger.jsonl", encoding="utf-8"):
        x = json.loads(line)
        if x.get("tag") != "judge" and x["case_id"] in cases:  # solution cost: agent + vision (as eval.gate.solution_cost)
            p = per[x["case_id"]]
            p[0] += x.get("prompt_tokens") or 0
            p[1] += x.get("completion_tokens") or 0
            p[2] += x.get("cost_usd") or 0.0
    n = len(cases)
    return {"in_tok": round(sum(p[0] for p in per.values()) / n), "out_tok": round(sum(p[1] for p in per.values()) / n),
            "cost": round(sum(p[2] for p in per.values()) / n, 6)}


def profile(run: Path, cases: list[str]) -> dict:
    res = load_jsonl(run / "results.jsonl")
    calls = [sum((res.get(c, {}).get("tool_counts") or {}).values()) for c in cases]
    turns = [res.get(c, {}).get("turns") or 0 for c in cases]
    return {"calls_mean": round(st.mean(calls), 2), "calls_median": st.median(calls), "turns_mean": round(st.mean(turns), 2),
            "turns_median": st.median(turns), **usage(run, set(cases)),
            "no_plan": sum(1 for c in cases if not res.get(c, {}).get("plan")),
            "hard_errors": sum(1 for c in cases if (res.get(c, {}).get("final_check") or {}).get("errors"))}


def samples(run: Path) -> dict:
    R, G = all_requests(), load_gold()
    res = load_jsonl(run / "results.jsonl")
    sc = [score_case(res.get(c, {}).get("plan"), G[c], float(R[c]["budget_usd"])) for c in G]
    out = {"score": round(sum(s["total"] for s in sc) / len(sc), 2), "exact": sum(s["exact_alloc"] for s in sc)}
    for k in ("evidence", "creative", "facts", "metrics", "comparisons"):
        out[k] = round(sum(s[k] for s in sc) / len(sc), 3)
    return {**out, **profile(run, list(G))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--v2", default="runs/final")
    ap.add_argument("--v2-samples", default="runs/reg_samples")
    ap.add_argument("--lean", default="runs/lean_slice")
    ap.add_argument("--lean-samples", default="runs/lean_samples")
    a = ap.parse_args()
    ids = slice_ids("lean72.txt")
    v2, ln = Path(a.v2), Path(a.lean)
    r2, rl = load_jsonl(v2 / "results.jsonl"), load_jsonl(ln / "results.jsonl")
    j2, jl = load_jsonl(v2 / "judgements.jsonl"), load_jsonl(ln / "judgements.jsonl") if (ln / "judgements.jsonl").exists() else {}

    def tools(r):
        return frozenset(k for k in (r.get("tool_counts") or {}) if k in OPTIONAL)

    agree = sum(1 for c in ids if _alloc_map(r2[c].get("plan") or {}) == _alloc_map((rl.get(c) or {}).get("plan") or {}))
    same_tools = sum(1 for c in ids if tools(r2[c]) == tools(rl.get(c) or {}))
    out = {"slice": {"v2": {**profile(v2, ids), "non_pass": sum(1 for c in ids if j2[c]["verdict"] != "PASS"),
                            "verdicts": dict(Counter(j2[c]["verdict"] for c in ids))},
                     "lean": {**profile(ln, ids), "non_pass": sum(1 for c in ids if (jl.get(c) or {}).get("verdict", "MISSING") != "PASS"),
                              "verdicts": dict(Counter((jl.get(c) or {}).get("verdict", "MISSING") for c in ids))},
                     "alloc_agreement_pct": round(100 * agree / len(ids), 1), "identical_optional_toolset_pct": round(100 * same_tools / len(ids), 1),
                     "flips": dict(Counter(f"{j2[c]['verdict']}->{(jl.get(c) or {}).get('verdict', 'MISSING')}" for c in ids
                                           if j2[c]["verdict"] != (jl.get(c) or {}).get("verdict")))},
           "samples": {"v2": samples(Path(a.v2_samples)), "lean": samples(Path(a.lean_samples))}}
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
