"""Count verifier warnings of given kinds on gold plans and on a run's plans (no model calls).

Usage (from code/): python -m eval.warncheck [--run runs/final]
Kinds: creative_credit (P1), test_cost (P2), creative_missing (P1 over-correction guard). A new warning must fire on 0 gold plans.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path

from agent.data import CaseEnv, all_requests
import importlib
import os

_V = importlib.import_module(os.environ.get("VERIFIER_MODULE", "agent.verifier"))
request_test_terms, verify = getattr(_V, "request_test_terms", lambda q: {"per_arm": [], "fees": [], "result_date": False}), _V.verify

ROOT = Path(__file__).resolve().parents[2]
KINDS = {
    "creative_credit": re.compile(r"^creative recommendation for .* credits the element"),
    "test_cost": re.compile(r"^proposed comparison .* is missing|^estimated_cost_usd .* != price per arm"),
    "creative_missing": re.compile(r"^the request asks for creative work"),
    "secondary_value": re.compile(r"secondary \S+ \S+ differs from the cited report"),
}


def kinds(warnings: list[str]) -> Counter:
    return Counter(k for w in warnings for k, p in KINDS.items() if p.search(w))


def plans_from_csv(path: Path) -> dict:
    cols = {"allocations_json": "allocations", "decision_metrics_json": "decision_metrics", "creative_recommendations_json": "creative_recommendations",
            "comparisons_json": "comparisons", "evidence_refs_json": "evidence_refs"}
    out = {}
    for r in csv.DictReader(open(path, encoding="utf-8")):
        p = {v: json.loads(r[k]) for k, v in cols.items()}
        p["unallocated_budget_usd"] = float(r["unallocated_budget_usd"])
        p["rationale"] = r["rationale"]
        out[r["case_id"]] = p
    return out


def plans_from_run(run: Path) -> dict:
    out = {}
    for line in open(run / "results.jsonl", encoding="utf-8"):
        r = json.loads(line)
        if r.get("plan"):
            out[r["case_id"]] = r["plan"]
    return out


def count(plans: dict) -> tuple[Counter, dict]:
    R = all_requests()
    tot, hits = Counter(), {}
    for cid, p in plans.items():
        k = kinds(verify(p, CaseEnv(R[cid]))["warnings"])
        tot.update({x: 1 for x in k})
        if k:
            hits[cid] = dict(k)
    return tot, hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default="runs/final")
    a = ap.parse_args()
    R = all_requests()
    terms = {c: request_test_terms(r["question"]) for c, r in R.items()}
    print("requests with a stated per-arm price:", sum(1 for t in terms.values() if t["per_arm"]),
          "fee:", sum(1 for t in terms.values() if t["fees"]), "result date:", sum(1 for t in terms.values() if t["result_date"]))
    g, gh = count(plans_from_csv(ROOT / "dataset" / "sample_output.csv"))
    print("gold plans (37) firing:", dict(g), gh)
    r, rh = count(plans_from_run(Path(a.run)))
    print(f"{a.run} plans firing:", dict(r))
    jp = Path(a.run) / "judgements.jsonl"
    if jp.exists():
        J = {json.loads(l)["case_id"]: json.loads(l) for l in open(jp, encoding="utf-8")}
        for kind, pat in (("creative_credit", r"isolat|credit"), ("test_cost", r"estimated_cost|available_for_test|fits_budget|fits_deadline")):
            flagged = {c for c, x in J.items() if x["verdict"] != "PASS" and re.search(pat, " ".join(x["judge"].get("issues", [])), re.I)}
            fired = {c for c, k in rh.items() if kind in k}
            print(f"  {kind}: judge-flagged {len(flagged)}, warning fires {len(fired)}, overlap {len(flagged & fired)}, fires on judge-PASS {sum(1 for c in fired if J.get(c, {}).get('verdict') == 'PASS')}")


if __name__ == "__main__":
    main()
