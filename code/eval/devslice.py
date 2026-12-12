"""Pick a stratified dev slice of scored cases (no gold) for reference-free ablation checks."""
from __future__ import annotations

import random
import re

from agent.data import CaseEnv, DATASET, load_requests

FEATURES = {
    "ab_test": lambda e, q: bool(e.get_ab_tests()["comparisons"]),
    "multi_limit": lambda e, q: _multi_limit(e),
    "superseded_outcome": lambda e, q: _multi_outcome(e),
    "pending": lambda e, q: '"pending"' in str(e.query_performance()).replace("'", '"'),
    "account_note": lambda e, q: "account note" in q.lower(),
    "require_at_least": lambda e, q: "at least" in q.lower(),
    "block_projection": lambda e, q: bool(re.search(r"block|project", q.lower())),
    "test_cost": lambda e, q: bool(re.search(r"per arm|each arm|arm", q.lower())),
    "net_value": lambda e, q: e.case["objective"] == "net_value",
    "max_outcomes": lambda e, q: e.case["objective"] == "max_confirmed_outcomes",
    "ge_operator": lambda e, q: e.case["secondary_operator"] == ">=",
    "creative": lambda e, q: bool(re.search(r"timestamp|opening|copy|image|video|creative", q.lower())),
}


def _multi_limit(e):
    seen = {}
    for l in e.get_limits()["ad_limits"]:
        seen[(l["scope_id"], l["ad_id"])] = seen.get((l["scope_id"], l["ad_id"]), 0) + 1
    return any(v > 1 for v in seen.values())


def _multi_outcome(e):
    for d in e.query_performance()["deliveries"]:
        rows = [o for o in d["outcome_reports"] if o.get("matches_success_event")]
        if len(rows) > 1:
            return True
    return False


def pick(n=30, seed=7) -> list[str]:
    reqs = load_requests(DATASET / "marketing_requests.csv")
    feats = {}
    for r in reqs:
        e = CaseEnv(r)
        feats[r["case_id"]] = {k: f(e, r["question"]) for k, f in FEATURES.items()}
    rng = random.Random(seed)
    chosen = []
    keys = list(FEATURES)
    while len(chosen) < n:
        for k in keys:
            pool = [c for c, f in feats.items() if f[k] and c not in chosen]
            if pool and len(chosen) < n:
                chosen.append(rng.choice(sorted(pool)))
    return sorted(chosen, key=lambda c: int(c.split("_")[1]))


if __name__ == "__main__":
    print(",".join(pick()))
