"""Run agent variants over the 37 samples (and an optional scored dev slice) and tabulate results.

Usage: python -m eval.ablate <variant> [<variant> ...] [--workers 8] [--cases case_01,case_02]
"""
from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from pathlib import Path

from agent.data import CaseEnv, all_requests, dumps
from agent.llm import Ledger
from agent.loop import Agent, Config
from agent.verifier import verify
from baselines.greedy import solve
from eval.score import SMALL, load_gold, score_case

RUNS = Path(__file__).resolve().parents[1] / "runs" / "ablation"

BASE = Config(name="baseline", provider="deepseek")
VARIANTS = {
    # (a) model choice
    "m_deepseek": replace(BASE, name="m_deepseek"),
    "m_subq": replace(BASE, name="m_subq", provider="subq"),
    "m_muse": replace(BASE, name="m_muse", provider="muse"),
    # (b) approach / retrieval / prompt / tools / multimodal / verifier
    "base": replace(BASE, name="base"),
    "deterministic": None,
    "hybrid": replace(BASE, name="hybrid", approach="hybrid"),
    "r_pack": replace(BASE, name="r_pack", retrieval="pack"),
    "r_sql": replace(BASE, name="r_sql", retrieval="sql"),
    "p_short": replace(BASE, name="p_short", prompt="short"),
    "t_minimal": replace(BASE, name="t_minimal", toolset="minimal"),
    # (c) remove one component
    "no_verifier": replace(BASE, name="no_verifier", verifier=False, max_revisions=0),
    "no_media": replace(BASE, name="no_media", media=False),
    "no_calc": replace(BASE, name="no_calc", calc=False),
    "no_cutoff_filter": replace(BASE, name="no_cutoff_filter", hide_future=False),
    # (d) bold ideas
    "x_tripwire": replace(BASE, name="x_tripwire", extras=["tripwire"]),
    "x_critic": replace(BASE, name="x_critic", extras=["critic"]),
    "x_claim_ledger": replace(BASE, name="x_claim_ledger", extras=["claim_ledger"]),
    "x_blind_creative": replace(BASE, name="x_blind_creative", extras=["blind_creative"]),
    "x_reversal": replace(BASE, name="x_reversal", extras=["reversal"]),
    "x_playbook": replace(BASE, name="x_playbook", extras=["playbook"]),
    "x_mask": replace(BASE, name="x_mask", extras=["mask"]),
    "x_compress": replace(BASE, name="x_compress", extras=["compress"]),
}


def set_base(provider: str):
    """Re-point every non-model variant at the chosen baseline provider."""
    for k, v in VARIANTS.items():
        if v is not None and not k.startswith("m_"):
            VARIANTS[k] = replace(v, provider=provider)


def run_one(case, cfg: Config, out: Path, ledger: Ledger, playbooks=None):
    if cfg is None:
        return {"case_id": case["case_id"], "plan": solve(case), "turns": 0, "elapsed_s": 0, "revisions": 0}
    seed = solve(case) if cfg.approach == "hybrid" else None
    pb = (playbooks.get(case["case_id"]) or playbooks.get("__all__")) if playbooks else None
    try:
        return Agent(case, cfg, ledger=ledger, out_dir=out / "traces", playbooks=pb, seed_plan=seed).run()
    except Exception as e:  # noqa: BLE001
        return {"case_id": case["case_id"], "plan": None, "error": repr(e)[:300]}


def run_variant(name: str, cases: list[str], workers: int, cfg: Config | None = None, playbooks=None, tag: str = ""):
    cfg = cfg if cfg is not None or name == "deterministic" else VARIANTS[name]
    R = all_requests()
    if cfg is not None and "playbook" in cfg.extras and playbooks is None:
        from eval.playbook import crossfit
        playbooks = crossfit(sample_cases())
    out = RUNS / (name + tag)
    out.mkdir(parents=True, exist_ok=True)
    res_path = out / "results.jsonl"
    done = {}
    if res_path.exists():
        for line in open(res_path, encoding="utf-8"):
            r = json.loads(line)
            if r.get("plan"):
                done[r["case_id"]] = r
    todo = [c for c in cases if c not in done]
    ledger = Ledger(out / "ledger.jsonl")
    t0 = time.time()
    with ThreadPoolExecutor(workers) as ex:
        futs = [ex.submit(run_one, R[c], cfg, out, ledger, playbooks) for c in todo]
        for fut in as_completed(futs):
            r = fut.result()
            done[r["case_id"]] = r
            with open(res_path, "a", encoding="utf-8") as f:
                f.write(dumps({k: r.get(k) for k in ("case_id", "plan", "verdict", "turns", "elapsed_s", "revisions", "tool_counts", "retrieved", "error")}) + "\n")
    return summarize(name + tag, cases, time.time() - t0)


def summarize(name: str, cases: list[str], wall=None) -> dict:
    out = RUNS / name
    R = all_requests()
    G = load_gold()
    res = {}
    for line in open(out / "results.jsonl", encoding="utf-8"):
        r = json.loads(line)
        if r.get("plan") or r["case_id"] not in res:
            res[r["case_id"]] = r
    rows = []
    for c in cases:
        r = res.get(c, {})
        plan = r.get("plan")
        sc = score_case(plan, G[c], float(R[c]["budget_usd"])) if c in G else None
        hard = len(verify(plan, CaseEnv(R[c]))["errors"]) if plan else 99
        rows.append({"case_id": c, "score": sc, "hard_errors": hard, "turns": r.get("turns"), "elapsed_s": r.get("elapsed_s"), "failed": not plan})
    led = [json.loads(l) for l in open(out / "ledger.jsonl", encoding="utf-8")] if (out / "ledger.jsonl").exists() else []
    led = [l for l in led if l["case_id"] in set(cases)]
    scored = [x for x in rows if x["score"]]
    mean = lambda xs: round(sum(xs) / len(xs), 2) if xs else None  # noqa: E731
    summary = {
        "variant": name, "n": len(rows),
        "score": mean([x["score"]["total"] for x in scored]),
        "score_templated": mean([x["score"]["total"] for x in scored if x["case_id"] not in SMALL]),
        "score_small": mean([x["score"]["total"] for x in scored if x["case_id"] in SMALL]),
        "exact_alloc": sum(x["score"]["exact_alloc"] for x in scored),
        **{f"p_{k}": mean([x["score"][k] for x in scored]) for k in ("alloc", "metrics", "comparisons", "evidence", "creative", "facts")},
        "hard_error_cases": sum(1 for x in rows if x["hard_errors"]),
        "failed": sum(1 for x in rows if x["failed"]),
        "calls": len(led), "tokens_in": sum(l["prompt_tokens"] for l in led), "tokens_out": sum(l["completion_tokens"] for l in led),
        "cost_usd": round(sum(l["cost_usd"] for l in led), 4),
        "mean_turns": mean([x["turns"] for x in rows if x["turns"]]),
        "mean_case_s": mean([x["elapsed_s"] for x in rows if x["elapsed_s"]]),
        "wall_s": round(wall, 1) if wall else None,
    }
    (out / "summary.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=1), encoding="utf-8")
    return summary


def sample_cases():
    return list(load_gold())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("variants", nargs="+")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--cases", default="")
    ap.add_argument("--tag", default="")
    ap.add_argument("--base", default="")
    a = ap.parse_args()
    if a.base:
        set_base(a.base)
    cases = a.cases.split(",") if a.cases else sample_cases()
    for v in a.variants:
        s = run_variant(v, cases, a.workers, tag=a.tag)
        print(json.dumps(s))
