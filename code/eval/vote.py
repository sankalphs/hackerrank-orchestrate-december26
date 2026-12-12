"""Cross-model vote (bold idea 2): combine finished variant runs by majority on the allocation set.

The plan of the first variant (in priority order) that agrees with the majority is kept.
With no majority the priority variant's plan is kept. Cost = sum of the member runs.
"""
from __future__ import annotations

import json
import sys
from collections import Counter

from eval.ablate import RUNS, sample_cases, summarize


def key(plan):
    if not plan:
        return None
    return tuple(sorted((a.get("ad_variant_id"), (a.get("scope") or {}).get("scope_id"), round(float(a.get("allocation_usd") or 0))) for a in plan.get("allocations") or []))


def vote(members: list[str], name: str, cases=None):
    cases = cases or sample_cases()
    res = {}
    for m in members:
        for line in open(RUNS / m / "results.jsonl", encoding="utf-8"):
            r = json.loads(line)
            if r.get("plan"):
                res.setdefault(m, {})[r["case_id"]] = r
    out = RUNS / name
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "results.jsonl", "w", encoding="utf-8") as f:
        for c in cases:
            plans = [(m, res.get(m, {}).get(c)) for m in members]
            keys = Counter(key(r["plan"]) for _, r in plans if r)
            top, n = keys.most_common(1)[0] if keys else (None, 0)
            pick = next((r for _, r in plans if r and n >= 2 and key(r["plan"]) == top), None) or next((r for _, r in plans if r), None)
            if pick:
                f.write(json.dumps({**pick, "vote_agreement": n}) + "\n")
    with open(out / "ledger.jsonl", "w", encoding="utf-8") as f:
        for m in members:
            p = RUNS / m / "ledger.jsonl"
            if p.exists():
                f.write(p.read_text(encoding="utf-8"))
    return summarize(name, cases)


if __name__ == "__main__":
    print(json.dumps(vote(sys.argv[2:], sys.argv[1])))
