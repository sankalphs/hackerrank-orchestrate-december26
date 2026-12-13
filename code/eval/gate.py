"""Fix gate report: samples, hard/control slices and cost, before vs after (see docs/fix_plan.md).

Usage (from code/):
  python -m eval.gate judge  --run runs/fix_p12/slices            # judge a slice run (only its cases)
  python -m eval.gate report --run runs/fix_p12/slices --samples runs/fix_p12/samples_r1 runs/fix_p12/samples_r2
Baselines: runs/final (slices) and runs/reg_samples (samples). "before (new checks)" re-runs today's verifier on the
stored runs/final plans and keeps the stored judge verdicts, so it shows the effect of new warnings alone.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from agent.data import CaseEnv, all_requests
from eval.judge import deterministic_checks, final_verdict
from eval.score import load_gold, score_case

HERE = Path(__file__).resolve().parents[1]
SLICES = HERE / "eval" / "slices"
CATS = [  # first match wins; judge issues + verifier warnings of a non-PASS case
    ("P2 test cost/timing", r"estimated_cost|available_for_test|fits_budget|fits_deadline|test cost|timing|unfunded|test budget"),
    ("P1 creative credit", r"isolat|credit"),
    ("P3 metric value", r"secondary|spend_usd|qualifying_outcomes|matches no visible record"),
]


def load_jsonl(p: Path) -> dict:
    out = {}
    for line in open(p, encoding="utf-8"):
        r = json.loads(line)
        if r.get("plan") or r.get("verdict") or r["case_id"] not in out:
            out[r["case_id"]] = r
    return out


def slice_ids(name: str) -> list[str]:
    return [x.strip() for x in open(SLICES / name, encoding="utf-8") if x.strip()]


def category(j: dict) -> str:
    text = " ".join((j.get("judge") or {}).get("issues") or []) + " " + " ".join(j["checks"].get("warnings", []) + j["checks"].get("errors", []))
    for name, pat in CATS:
        if re.search(pat, text, re.I):
            return name
    return "other"


def solution_cost(run: Path, cases: set) -> tuple[float, int]:
    rows = [json.loads(l) for l in open(run / "ledger.jsonl", encoding="utf-8")]
    rows = [r for r in rows if r.get("tag") != "judge" and r["case_id"] in cases]
    return sum(r.get("cost_usd") or 0 for r in rows), len(cases)


def recheck(run: Path, cases: list[str]) -> dict:
    """Stored judge verdicts with today's deterministic checks."""
    R = all_requests()
    res, jud = load_jsonl(run / "results.jsonl"), load_jsonl(run / "judgements.jsonl")
    out = {}
    for c in cases:
        j = dict(jud[c])
        r = res.get(c, {})
        j["checks"] = deterministic_checks(r.get("plan"), CaseEnv(R[c]), set(r.get("retrieved") or []) if r.get("retrieved") is not None else None)
        j["verdict"] = final_verdict(j["checks"], j["judge"])
        out[c] = j
    return out


def summarize(J: dict, cases: list[str]) -> dict:
    v = Counter(J[c]["verdict"] for c in cases if c in J)
    cats = Counter(category(J[c]) for c in cases if c in J and J[c]["verdict"] != "PASS")
    return {"n": sum(v.values()), "PASS": v.get("PASS", 0), "REVIEW": v.get("REVIEW", 0), "FAIL": v.get("FAIL", 0), "cats": dict(cats)}


def sample_stats(run: Path) -> dict:
    R, G = all_requests(), load_gold()
    res = load_jsonl(run / "results.jsonl")
    sc = [score_case(res.get(c, {}).get("plan"), G[c], float(R[c]["budget_usd"])) for c in G]
    cost, n = solution_cost(run, set(G))
    return {"run": str(run), "score": round(sum(s["total"] for s in sc) / len(sc), 2), "exact": sum(s["exact_alloc"] for s in sc),
            "creative_part": round(sum(s["creative"] for s in sc) / len(sc), 3), "cost_per_case": round(cost / n, 5)}


# Mirrors agent/verifier.py _CREATIVE_ASK (kept here so the metric works with any verifier version).
CREATIVE_ASK = re.compile(r"\b(?:recommend|propose|suggest|write|draft|sketch|give|design|create|produce)\b[^.?!]{0,40}?\b(?:creative|edit|opening|headline|copy|sentence|cta|cut|image|still|shot|brief|variant|version|visual|line)s?\b"
                          r"|\bcreative (?:brief|recommendation|edit|change|idea)s?\b|\bnew (?:creative|cut|version|still|visual)s?\b", re.I)


def run_profile(run: Path, hard: list[str], ctrl: list[str]) -> dict:
    """Verdicts, categories, rec and proposed-test counts and solution cost of one slice run."""
    R = all_requests()
    J, res = load_jsonl(run / "judgements.jsonl"), load_jsonl(run / "results.jsonl")
    ids = hard + ctrl
    plans = {c: (res.get(c) or {}).get("plan") or {} for c in ids}
    cost, n = solution_cost(run, set(ids)) if (run / "ledger.jsonl").exists() else (0.0, len(ids))
    return {"hard127": summarize(J, hard), "control40": summarize(J, ctrl),
            "plans_with_rec": sum(1 for c in ids if plans[c].get("creative_recommendations")),
            "creative_ask_zero_rec": sum(1 for c in ids if CREATIVE_ASK.search(R[c]["question"]) and not plans[c].get("creative_recommendations")),
            "proposed_tests": sum(sum(1 for x in plans[c].get("comparisons") or [] if isinstance(x, dict) and x.get("status") == "proposed") for c in ids),
            "cases_with_proposed_test": sum(1 for c in ids if any(isinstance(x, dict) and x.get("status") == "proposed" for x in plans[c].get("comparisons") or [])),
            "solution_cost_per_case": round(cost / n, 5), "verdicts": {c: J[c]["verdict"] for c in ids if c in J}}


def compare(runs: dict, ref: str) -> dict:
    """Profiles of several slice runs; control40 flips of each run against the reference run."""
    hard, ctrl = slice_ids("hard127.txt"), slice_ids("control40.txt")
    prof = {k: run_profile(Path(v), hard, ctrl) for k, v in runs.items()}
    rv = prof[ref]["verdicts"]
    for k, p in prof.items():
        t = Counter((rv.get(c), p["verdicts"].get(c)) for c in ctrl)
        p["control40_vs_" + ref] = {f"{a}->{b}": n for (a, b), n in t.items() if a != b}
        p["hard127_vs_" + ref] = {f"{a}->{b}": n for (a, b), n in Counter((rv.get(c), p["verdicts"].get(c)) for c in hard).items() if a != b}
        del p["verdicts"]
    return prof


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["judge", "report", "compare"])
    ap.add_argument("--runs", nargs="*", default=[], help="compare: label=run_dir ... (first label is the reference)")
    ap.add_argument("--run", default="", help="judge/report: run dir; compare: output json path")
    ap.add_argument("--samples", nargs="*", default=[])
    ap.add_argument("--judge", default="subq")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    if a.mode == "compare":
        runs = dict(x.split("=", 1) for x in a.runs)
        out = compare(runs, next(iter(runs)))
        out["samples"] = [sample_stats(Path(s)) for s in a.samples]
        print(json.dumps(out, indent=1))
        if a.run:
            Path(a.run).write_text(json.dumps(out, indent=1), encoding="utf-8")
        return
    run = Path(a.run)
    if a.mode == "judge":
        from eval.report import evaluate
        rows = evaluate(run, a.judge, a.workers, HERE.parent / "dataset" / "marketing_requests.csv", only_run=True)
        print(Counter(r["verdict"] for r in rows))
        return
    base = HERE / "runs" / "final"
    hard, ctrl = slice_ids("hard127.txt"), slice_ids("control40.txt")
    old = load_jsonl(base / "judgements.jsonl")
    old_new = recheck(base, hard + ctrl)
    new = load_jsonl(run / "judgements.jsonl")
    out = {}
    for name, cases in (("hard127", hard), ("control40", ctrl)):
        out[name] = {"before": summarize(old, cases), "before_new_checks": summarize(old_new, cases), "after": summarize(new, cases)}
    trans = Counter((old[c]["verdict"], new[c]["verdict"]) for c in ctrl if c in new)
    out["control40"]["transitions"] = {f"{a}->{b}": n for (a, b), n in trans.items()}
    cb, n = solution_cost(base, set(hard + ctrl))
    ca, _ = solution_cost(run, set(hard + ctrl))
    out["cost_per_case_slices"] = {"before": round(cb / n, 5), "after": round(ca / n, 5), "ratio": round(ca / cb, 3) if cb else None}
    out["samples"] = {"before": sample_stats(HERE / "runs" / "reg_samples"), "after": [sample_stats(Path(s)) for s in a.samples]}
    if a.samples:
        after = out["samples"]["after"]
        out["samples"]["after_mean_score"] = round(sum(s["score"] for s in after) / len(after), 2)
        out["samples"]["after_min_exact"] = min(s["exact"] for s in after)
    res = load_jsonl(run / "results.jsonl")
    out["revisions_after"] = {"cases_revised": sum(1 for c in hard + ctrl if (res.get(c) or {}).get("revisions")),
                              "accepted": sum(1 for c in hard + ctrl if (res.get(c) or {}).get("accepted"))}
    print(json.dumps(out, indent=1))
    if run.resolve() != base.resolve():
        (run / "gate.json").write_text(json.dumps(out, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
