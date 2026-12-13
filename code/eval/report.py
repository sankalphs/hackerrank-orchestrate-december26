"""Write evaluation/evaluation.md (one verdict per scored case) and evaluation/usage_report.md.

Usage (from code/): python -m eval.report --run-dir runs/final --judge subq --workers 8
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from agent.data import CaseEnv, DATASET, load_requests
from agent.llm import PROVIDERS, Ledger
from eval.judge import deterministic_checks, final_verdict, live_media_answers, llm_judge

HERE = Path(__file__).resolve().parents[1]


def load_results(run_dir: Path) -> dict:
    res = {}
    for line in open(run_dir / "results.jsonl", encoding="utf-8"):
        r = json.loads(line)
        if r.get("plan") or r["case_id"] not in res:
            res[r["case_id"]] = r
    return res


def load_traces(trace_dir: Path) -> dict:
    """Rebuild results from the shipped agent traces (traces/<case>.json, retries in traces/retryN/<case>.json).
    Same choice as main.solve_case: attempts in order; a later attempt replaces the kept one only with fewer verifier errors."""
    attempts: dict[str, list] = {}
    for sub in [trace_dir] + sorted(p for p in trace_dir.glob("retry*") if p.is_dir()):
        for p in sorted(sub.glob("case_*.json")):
            d = json.loads(p.read_text(encoding="utf-8"))
            attempts.setdefault(d["case_id"], []).append(d)
    res = {}
    for cid, ds in attempts.items():
        best = None
        for d in ds:
            if not d.get("plan"):
                continue
            ne = len((d.get("verdict") or {}).get("errors") or [])
            if best is None or ne < best[0]:
                best = (ne, d)
        d = best[1] if best else ds[-1]
        res[cid] = {"case_id": cid, "plan": d.get("plan"), "retrieved": d.get("retrieved"), "tool_counts": d.get("tool_counts"),
                    "turns": d.get("turns"), "revisions": d.get("revisions"), "trace": d.get("trace")}
    return res


def _trace_of(run_dir: Path, r: dict, case_id: str):
    if r.get("trace") is not None:
        return r["trace"]
    p = run_dir / "traces" / f"{case_id}.json"
    return json.loads(p.read_text(encoding="utf-8")).get("trace") if p.exists() else None


def evaluate(run_dir: Path, judge_provider: str, workers: int, input_csv: Path, only_run: bool = False, traces: Path | None = None) -> list[dict]:
    reqs = load_requests(input_csv)
    res = load_traces(traces) if traces else load_results(run_dir)
    if only_run or traces:  # judge only the cases this run produced (dev slices, or the traces given)
        reqs = [c for c in reqs if c["case_id"] in res]
    jpath = run_dir / "judgements.jsonl"
    done = {}
    if jpath.exists():
        for line in open(jpath, encoding="utf-8"):
            j = json.loads(line)
            done[j["case_id"]] = j
    ledger = Ledger(run_dir / "ledger.jsonl") if judge_provider != "none" else None

    def one(case):
        r = res.get(case["case_id"], {})
        plan = r.get("plan")
        env = CaseEnv(case)
        checks = deterministic_checks(plan, env, set(r.get("retrieved") or []) if r.get("retrieved") is not None else None)
        if judge_provider == "none":  # judge off: verdict from the deterministic checks only
            judge = {"verdict": "NOT RUN", "issues": []}
        else:
            judge = llm_judge(case, plan, checks, provider=judge_provider, ledger=ledger,
                              live_media=live_media_answers(_trace_of(run_dir, r, case["case_id"])))
        return {"case_id": case["case_id"], "verdict": final_verdict(checks, judge), "checks": checks, "judge": judge,
                "tools": r.get("tool_counts"), "turns": r.get("turns"), "revisions": r.get("revisions"),
                "allocations": (plan or {}).get("allocations"), "unallocated": (plan or {}).get("unallocated_budget_usd")}

    for case in reqs:  # checks are cheap and may have changed since judging: recompute them, keep the judge result
        j = done.get(case["case_id"])
        if j:
            r = res.get(case["case_id"], {})
            j["checks"] = deterministic_checks(r.get("plan"), CaseEnv(case), set(r.get("retrieved") or []) if r.get("retrieved") is not None else None)
            j["verdict"] = final_verdict(j["checks"], j["judge"])
    todo = [c for c in reqs if c["case_id"] not in done]
    with ThreadPoolExecutor(workers) as ex:
        for j in ex.map(one, todo):
            done[j["case_id"]] = j
            if judge_provider != "none":  # never store check-only verdicts as judgements
                with open(jpath, "a", encoding="utf-8") as f:
                    f.write(json.dumps(j, ensure_ascii=False) + "\n")
    return [done[c["case_id"]] for c in reqs]


def write_evaluation(rows: list[dict], path: Path, judge_model: str):
    cnt = Counter(r["verdict"] for r in rows)
    lines = ["# Evaluation", "",
             "Each scored case gets one verdict. The evaluator combines deterministic checks (schema, budget, eligibility, scope caps, ad limits, "
             "secondary limit, evidence IDs existing and visible at `as_of`, evidence actually retrieved by a tool, metric recomputation, test-cost arithmetic) "
             f"with an LLM judge (`{judge_model}`, a different model from the agent) that reads the full cutoff-filtered evidence pack and the plan.",
             "", "- PASS: no hard error, no warning, judge PASS.", "- REVIEW: a warning or a judge REVIEW.", "- FAIL: a hard verifier error or a judge FAIL.", "",
             f"Totals: PASS {cnt.get('PASS', 0)}, REVIEW {cnt.get('REVIEW', 0)}, FAIL {cnt.get('FAIL', 0)} of {len(rows)} cases.", "",
             "Columns: judge scores 0-2 per axis; steps = the agent's tool calls (name x count), turns and verifier revisions; reason = verifier errors and warnings first, then judge issues.", "",
             "| case_id | verdict | evidence | reasoning | decision | allocations | steps | reason |", "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        j = r["judge"] or {}
        al = "; ".join(f'{a.get("ad_variant_id")}@{(a.get("scope") or {}).get("scope_id")}=${a.get("allocation_usd")}' for a in (r.get("allocations") or [])) or "none"
        notes = [*r["checks"]["errors"][:2], *r["checks"]["warnings"][:1], *[str(i) for i in (j.get("issues") or [])[:2]]]
        note = " / ".join(n.replace("|", "/").replace("\n", " ")[:160] for n in notes)
        steps = " ".join(f"{k}x{v}" for k, v in (r.get("tools") or {}).items()) + f'; turns {r.get("turns")}, revisions {r.get("revisions")}'
        lines.append(f'| {r["case_id"]} | {r["verdict"]} | {j.get("evidence", "")} | {j.get("reasoning", "")} | {j.get("decision", "")} | {al} (unallocated ${r.get("unallocated")}) | {steps} | {note or "no issue"} |')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _aggregate(recs: list) -> dict:
    by = defaultdict(lambda: Counter())
    for r in recs:
        k = (r["provider"], r["model"], r["tag"])
        by[k]["calls"] += 1
        by[k]["in"] += r["prompt_tokens"] or 0
        by[k]["out"] += r["completion_tokens"] or 0
        by[k]["reason"] += r.get("reasoning_tokens") or 0
        by[k]["cached"] += r.get("cached_tokens") or 0
        by[k]["cost"] += r["cost_usd"]
    return by


def write_usage(run_dir: Path, path: Path, n_requests: int, extra_ledgers=(), cached_ledgers=()):
    """Main table = calls made in this run (run ledger + extra_ledgers written during the run).
    cached_ledgers = one-time media cards built before the run and reused: reported in their own section."""
    recs = [json.loads(l) for l in open(run_dir / "ledger.jsonl", encoding="utf-8")]
    for p in extra_ledgers:
        recs += [json.loads(l) for l in open(p, encoding="utf-8")]
    by = _aggregate(recs)
    tot = Counter()
    for v in by.values():
        tot.update(v)
    price = "; ".join(f'{p["model"]}: ${p["price_in"]}/M in, ${p["price_out"]}/M out' for p in PROVIDERS.values())
    lines = ["# Token usage and cost", "",
             f"Run: final full-dataset run that produced `output.csv` ({n_requests} requests): every model call made in this run, including retries, verifier revisions, live creative inspection and the evaluator judge (one pass). Media cards built before this run are listed separately below.",
             "", f"Price basis: {price}. ZenMux returns the billed cost per call and that value is used directly. The TokenRouter DeepSeek model is the free tier ($0).",
             "Claude models: not used. The Anthropic key had no credit during the challenge.", "",
             "| provider | model | purpose | calls | input tokens | output tokens | reasoning tokens (in output) | cached input | est. cost USD |", "|---|---|---|---|---|---|---|---|---|"]
    for (prov, model, tag), v in sorted(by.items()):
        lines.append(f'| {prov} | {model} | {tag} | {v["calls"]} | {v["in"]:,} | {v["out"]:,} | {v["reason"]:,} | {v["cached"]:,} | {v["cost"]:.4f} |')
    total_tokens = tot["in"] + tot["out"]
    lines += [f'| **total** | | | **{tot["calls"]}** | **{tot["in"]:,}** | **{tot["out"]:,}** | {tot["reason"]:,} | {tot["cached"]:,} | **{tot["cost"]:.4f}** |', "",
              "Per model:", "", "| model | calls | input | output | cost USD |", "|---|---|---|---|---|"]
    pm = defaultdict(Counter)
    for (prov, model, tag), v in by.items():
        pm[model].update(v)
    for m, v in sorted(pm.items()):
        lines.append(f'| {m} | {v["calls"]} | {v["in"]:,} | {v["out"]:,} | {v["cost"]:.4f} |')
    lines += ["", f"- Total tokens: {total_tokens:,}", f"- Average tokens per request: {total_tokens / n_requests:,.0f}",
              f"- Estimated total cost: ${tot['cost']:.4f}", f"- Estimated cost per request: ${tot['cost'] / n_requests:.5f}",
              f"- Model calls per request: {tot['calls'] / n_requests:.1f}"]
    agent = Counter()
    for (prov, model, tag), v in by.items():
        if tag != "judge":
            agent.update(v)
    lines += ["", "Solution only (agent, retries, live creative inspection; evaluator judge excluded; cached cards excluded):", "",
              f"- Calls: {agent['calls']:,}; input tokens: {agent['in']:,}; output tokens: {agent['out']:,}",
              f"- Total tokens: {agent['in'] + agent['out']:,}; average per request: {(agent['in'] + agent['out']) / n_requests:,.0f}",
              f"- Estimated cost: ${agent['cost']:.4f}; per request: ${agent['cost'] / n_requests:.5f}"]
    crecs = [json.loads(l) for p in cached_ledgers for l in open(p, encoding="utf-8")]
    if crecs:
        cby = _aggregate(crecs)
        ctot = Counter()
        for v in cby.values():
            ctot.update(v)
        lines += ["", "## One-time cached media cards (built before this run, reused, not rebuilt)", "",
                  "One description card per image or video, read by `inspect_creative` and the judge pack. They were built once before this run "
                  f"(ledgers: {', '.join('`' + Path(p).relative_to(HERE).as_posix() + '`' for p in cached_ledgers)}) and are not part of the totals above.", "",
                  "| provider | model | purpose | calls | input tokens | output tokens | reasoning tokens (in output) | cached input | est. cost USD |", "|---|---|---|---|---|---|---|---|---|"]
        for (prov, model, tag), v in sorted(cby.items()):
            lines.append(f'| {prov} | {model} | {tag} | {v["calls"]} | {v["in"]:,} | {v["out"]:,} | {v["reason"]:,} | {v["cached"]:,} | {v["cost"]:.4f} |')
        lines += ["", f"- Total including the cached cards: {tot['calls'] + ctot['calls']:,} calls, {total_tokens + ctot['in'] + ctot['out']:,} tokens, ${tot['cost'] + ctot['cost']:.4f}"]
    jc = sum(v["calls"] for (p_, m_, t_), v in by.items() if t_ == "judge")
    if (run_dir / "judged_twice.flag").exists():  # set by hand only for a run whose judge ran over all cases twice (runs/final before the freeze)
        lines += ["", f"Note: the judge rows cover {jc} calls. The evaluator ran twice over all {n_requests} cases: the first judge pack lacked peer creative cards "
                  "and cross-scope video segments of the case ads, so all cases were judged again with the full pack. evaluation.md uses the second pass."]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", default=str(HERE / "runs" / "final"))
    ap.add_argument("--judge", default="subq")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--input", default=str(DATASET / "marketing_requests.csv"))
    ap.add_argument("--traces", default=None, help="rebuild results from agent trace JSONs in this dir (e.g. traces/) instead of run-dir/results.jsonl")
    ap.add_argument("--out", default=str(HERE / "evaluation" / "evaluation.md"))
    a = ap.parse_args()
    rd = Path(a.run_dir)
    if a.judge != "none" and a.judge not in PROVIDERS:
        ap.error(f"--judge must be one of {sorted(PROVIDERS)} or none")
    rows = evaluate(rd, a.judge, a.workers, Path(a.input), traces=Path(a.traces) if a.traces else None)
    write_evaluation(rows, Path(a.out), PROVIDERS[a.judge]["model"] if a.judge != "none" else "none (judge off; stored verdicts reused where present)")
    if (rd / "ledger.jsonl").exists():
        in_run = [p for p in (rd / "ledger_media_cards.jsonl",) if p.exists()]  # cards built during this run
        cached = [p for p in (HERE / "runs" / "ledger_media.jsonl", HERE / "runs" / "cards_gallery" / "ledger.jsonl") if p.exists()]  # built before, reused
        write_usage(rd, Path(a.out).parent / "usage_report.md", len(rows), in_run, cached)
    else:
        print("no ledger.jsonl in", rd, "- usage_report.md not rewritten")
    print(Counter(r["verdict"] for r in rows))


if __name__ == "__main__":
    main()
