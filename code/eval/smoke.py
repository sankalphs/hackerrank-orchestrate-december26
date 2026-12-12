"""No-LLM smoke test: run every data tool and the verifier on every request. Prints only failures.

Usage (from code/): python -m eval.smoke
"""
from __future__ import annotations

import json
import traceback
from pathlib import Path

from agent.data import CaseEnv, load_requests
from agent.media import CreativeInspector
from agent.verifier import verify

DATASET = Path(__file__).resolve().parent.parent.parent / "dataset"


def main():
    reqs = load_requests(DATASET / "marketing_requests.csv") + load_requests(DATASET / "sample_marketing_requests.csv")
    insp = CreativeInspector(enabled=True)
    bad = 0
    leaks = 0
    for c in reqs:
        try:
            e = CaseEnv(c)
            e.get_case(); e.get_brief(); sc = e.list_scopes()
            perf = e.query_performance()
            ids = [d["delivery_id"] for d in perf["deliveries"]]
            e.get_delivery(ids[:5]); e.get_peer_ads(); e.get_limits(); ab = e.get_ab_tests(); e.get_video_segments()
            ads = sorted({d["ad_id"] for d in perf["deliveries"]})
            insp(e, ads)
            blob = json.dumps([perf, ab], default=str)
            if any(d["delivery_date"] > e.as_of for d in perf["deliveries"]):
                leaks += 1
            v = verify({"allocations": [], "unallocated_budget_usd": float(c["budget_usd"]), "decision_metrics": [],
                        "creative_recommendations": [], "comparisons": [], "evidence_refs": [{"source_id": c["case_id"], "detail": "x"}],
                        "rationale": "hold"}, e)
            assert isinstance(v["errors"], list) and blob
            if "error" in e.get_brief():
                print(c["case_id"], "no brief"); bad += 1
        except Exception:  # noqa: BLE001
            bad += 1
            print(c["case_id"], traceback.format_exc(limit=2)[-300:])
    print(f"smoke: {len(reqs)} cases, {bad} failures, {leaks} cutoff leaks")


if __name__ == "__main__":
    main()
