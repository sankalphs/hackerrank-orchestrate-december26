"""Run the campaign-planning agent over a requests CSV and write output.csv.

Usage (from code/):
  python main.py --input ../dataset/marketing_requests.csv --output ../output.csv --config final --workers 8
  python main.py --cards        # build cached media cards first (one-time)

Every case is solved by a tool-calling LLM agent (agent/loop.py). Deterministic code only provides
tools, the calculator, the verifier and the schema validator.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from agent.data import CaseEnv, dumps, load_requests  # noqa: E402
from agent.llm import Ledger  # noqa: E402
from agent.loop import Agent, Config  # noqa: E402
from agent.verifier import COLUMNS, verify  # noqa: E402

CONFIGS = {
    # Filled in from the Phase 4-6 ablation results; see docs/final_plan.md.
    "final": Config(name="final", provider="muse"),
}


def fingerprint(cfg) -> dict:
    """Hash of the config and the agent code that shapes a plan; a resumed run must match it."""
    import hashlib
    files = ["agent/prompts.py", "agent/verifier.py", "agent/loop.py", "agent/data.py", "agent/calc.py", "agent/media.py", "agent/llm.py"]
    h = hashlib.sha256(repr(cfg).encode())
    for f in files:
        h.update((HERE / f).read_bytes().replace(b"\r\n", b"\n"))
    return {"config": repr(cfg), "code_sha256": h.hexdigest()}


def to_row(case_id: str, plan: dict) -> dict:
    j = lambda v: json.dumps(v if isinstance(v, list) else [], ensure_ascii=False, separators=(",", ":"))  # noqa: E731
    un = plan.get("unallocated_budget_usd")
    return {"case_id": case_id, "allocations_json": j(plan.get("allocations")),
            "unallocated_budget_usd": (int(un) if isinstance(un, (int, float)) and float(un).is_integer() else un),
            "decision_metrics_json": j(plan.get("decision_metrics")), "creative_recommendations_json": j(plan.get("creative_recommendations")),
            "comparisons_json": j(plan.get("comparisons")), "evidence_refs_json": j(plan.get("evidence_refs")),
            "rationale": (plan.get("rationale") or "").strip()}


def solve_case(case, cfg, out_dir, ledger, providers=None):
    """Run the agent. Retry fresh (same model, then a fallback model) only while the verifier reports hard errors.
    No code repairs the plan: if errors remain, the agent's best plan ships and the evaluator marks it."""
    providers = providers or [cfg.provider, cfg.provider, "subq"]
    best = None
    for k, prov in enumerate(providers):
        c = replace(cfg, provider=prov)
        tdir = out_dir / "traces" if k == 0 else out_dir / "traces" / f"retry{k}"
        try:
            r = Agent(case, c, ledger=ledger, out_dir=tdir).run()
        except Exception as e:  # noqa: BLE001
            r = {"case_id": case["case_id"], "plan": None, "error": repr(e)[:300]}
        r["attempt"], r["provider"] = k + 1, prov
        if r.get("plan"):
            v = verify(r["plan"], CaseEnv(case))
            r["final_check"] = v
            if best is None or len(v["errors"]) < len(best["final_check"]["errors"]):
                best = r
            if v["ok"]:
                break
    out = best or r
    out["attempts_done"] = True
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default=str(HERE.parent / "dataset" / "marketing_requests.csv"))
    ap.add_argument("--output", default=str(HERE.parent / "output.csv"))
    ap.add_argument("--config", default="final")
    ap.add_argument("--provider", default=None)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--run-dir", default=str(HERE / "runs" / "final"))
    ap.add_argument("--cards", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--cases", default="", help="comma-separated case_ids (debug slices)")
    a = ap.parse_args()
    if a.cards:
        from agent.media import build_all
        build_all(Ledger(Path(a.run_dir) / "ledger.jsonl"))
        return
    cfg = CONFIGS[a.config]
    if a.provider:
        cfg = replace(cfg, provider=a.provider)
    reqs = load_requests(Path(a.input))
    if a.cases:
        keep = set(a.cases.split(","))
        reqs = [r for r in reqs if r["case_id"] in keep]
    if a.limit:
        reqs = reqs[: a.limit]
    out_dir = Path(a.run_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(out_dir / "ledger.jsonl")
    if cfg.media:  # build any missing media cards first (no-op when the cache is complete)
        from agent.media import build_all
        build_all(Ledger(out_dir / "ledger_media_cards.jsonl"))
    res_path = out_dir / "results.jsonl"
    fp_path, fp = out_dir / "fingerprint.json", fingerprint(cfg)
    if res_path.exists() and (not fp_path.exists() or json.loads(fp_path.read_text(encoding="utf-8")) != fp):
        # never resume results made by other code or another config: they would ship silently as this run
        sys.exit(f"{res_path} was made by another code version or config (fingerprint differs or is missing). Use a new --run-dir.")
    fp_path.write_text(json.dumps(fp, indent=1), encoding="utf-8")
    done = {}
    if res_path.exists():  # resume
        for line in open(res_path, encoding="utf-8"):
            r = json.loads(line)
            if r.get("plan") and r.get("attempts_done"):
                done[r["case_id"]] = r
    todo = [r for r in reqs if r["case_id"] not in done]
    t0 = time.time()
    with ThreadPoolExecutor(a.workers) as ex:
        futs = [ex.submit(solve_case, c, cfg, out_dir, ledger) for c in todo]
        for i, fut in enumerate(as_completed(futs), 1):
            r = fut.result()
            done[r["case_id"]] = r
            with open(res_path, "a", encoding="utf-8") as f:
                f.write(dumps({k: r.get(k) for k in ("case_id", "plan", "accepted", "verdict", "final_check", "attempt", "provider", "attempts_done", "turns", "elapsed_s", "revisions", "tool_counts", "retrieved", "error")}) + "\n")
            print(f"[{i}/{len(todo)}] {r['case_id']} ok={bool(r.get('plan'))} {round(time.time() - t0)}s", flush=True)
    missing = [c["case_id"] for c in reqs if not (done.get(c["case_id"]) or {}).get("plan")]
    if missing:  # never fill a missing result; rerun to resume
        print("NO PLAN for", len(missing), "cases:", " ".join(missing), "- rerun the same command to retry them.")
        sys.exit(1)
    with open(a.output, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\n")
        w.writeheader()
        for c in reqs:
            w.writerow(to_row(c["case_id"], done[c["case_id"]]["plan"]))
    print("wrote", a.output, len(reqs), "rows")


if __name__ == "__main__":
    main()
