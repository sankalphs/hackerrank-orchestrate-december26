"""Collect every ablation summary into one markdown table (code/docs/ablation_results.md)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from eval.ablate import RUNS, sample_cases, summarize

COLS = ["variant", "n", "score", "score_templated", "score_small", "exact_alloc", "p_alloc", "p_metrics", "p_comparisons",
        "p_evidence", "p_creative", "p_facts", "hard_error_cases", "failed", "calls", "tokens_in", "tokens_out", "cost_usd",
        "mean_turns", "mean_case_s"]


def collect(names=None, cases=None):
    rows = []
    for d in sorted(RUNS.iterdir()):
        if not (d / "results.jsonl").exists() or (names and d.name not in names):
            continue
        if d.name.endswith(("_probe", "_dev", "_whatif")) or d.name in ("x_jev",):
            continue
        rows.append(summarize(d.name, cases or sample_cases()))
    return rows


def to_md(rows):
    out = ["| " + " | ".join(COLS) + " |", "|" + "---|" * len(COLS)]
    for r in rows:
        out.append("| " + " | ".join(str(r.get(c, "")) for c in COLS) + " |")
    return "\n".join(out)


if __name__ == "__main__":
    rows = collect(sys.argv[1:] or None)
    md = to_md(rows)
    p = Path(__file__).resolve().parents[1] / "docs" / "ablation_table.md"
    p.write_text(md + "\n", encoding="utf-8")
    print(md)
    dcols = ["variant", "n", "PASS", "REVIEW", "FAIL", "judge_evidence", "judge_reasoning", "judge_decision", "hard_error_cases",
             "warnings_per_case", "agree_greedy", "agent_cost_usd", "agent_tokens_in", "agent_tokens_out", "judge_cost_usd"]
    drows = [json.loads((d / "dev_summary.json").read_text(encoding="utf-8")) for d in sorted(RUNS.iterdir()) if (d / "dev_summary.json").exists()]
    dmd = "\n".join(["| " + " | ".join(dcols) + " |", "|" + "---|" * len(dcols)] +
                    ["| " + " | ".join(str(r.get(c, "")) for c in dcols) + " |" for r in drows])
    (p.parent / "dev_table.md").write_text(dmd + "\n", encoding="utf-8")
    print(dmd)
