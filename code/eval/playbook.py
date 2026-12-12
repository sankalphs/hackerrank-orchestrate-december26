"""Self-written playbooks (bold idea 3): a model distils worked samples into short decision notes.

For the ablation we cross-fit: the playbook used on fold A is written only from fold B, so no case
sees its own gold answer. For the final run the playbook is written from all 37 samples.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from agent.data import DATASET
from agent.llm import ChatClient

CACHE = Path(__file__).resolve().parents[1] / "cache"

SYS = ("You write a compact playbook for an analyst agent that turns marketing requests into budget plans. "
       "Read the worked examples (request + gold plan). Extract general, reusable rules: how outcomes, secondary limits, "
       "pending reports, eligibility, caps, ad limits, tests, test costs and creative recommendations are handled, and how "
       "each output field is filled. Do not mention specific case IDs, ad IDs or numbers. Max 900 words, numbered rules.")


def _examples(case_ids):
    req = {r["case_id"]: r for r in csv.DictReader(open(DATASET / "sample_marketing_requests.csv", encoding="utf-8"))}
    gold = {r["case_id"]: r for r in csv.DictReader(open(DATASET / "sample_output.csv", encoding="utf-8"))}
    parts = []
    for c in case_ids:
        r, g = req[c], gold[c]
        parts.append(json.dumps({"request": {k: r[k] for k in ("question", "budget_usd", "objective", "secondary_metric", "secondary_operator", "secondary_limit_pct", "as_of", "decision_deadline")},
                                 "gold": {k: g[k] for k in ("allocations_json", "unallocated_budget_usd", "comparisons_json", "creative_recommendations_json", "rationale")}}, ensure_ascii=False))
    return "\n".join(parts)


def write_playbook(case_ids, name, provider="subq", ledger=None) -> str:
    path = CACHE / f"playbook_{name}.md"
    if path.exists():
        return path.read_text(encoding="utf-8")
    client = ChatClient(provider, ledger=ledger, case_id=f"playbook_{name}", tag="playbook", reasoning_effort="low")
    j = client.chat([{"role": "system", "content": SYS}, {"role": "user", "content": _examples(case_ids)}], max_tokens=8000)
    txt = j["choices"][0]["message"].get("content") or ""
    CACHE.mkdir(exist_ok=True)
    path.write_text(txt, encoding="utf-8")
    return txt


def crossfit(case_ids, ledger=None) -> dict:
    a = case_ids[::2]
    b = case_ids[1::2]
    pa = write_playbook(b, "foldA", ledger=ledger)  # used on fold A
    pb = write_playbook(a, "foldB", ledger=ledger)  # used on fold B
    out = {c: {"text": pa} for c in a} | {c: {"text": pb} for c in b}
    # Scored cases never appear in the samples, so they may use a playbook from all samples.
    out["__all__"] = {"text": write_playbook(case_ids, "all", ledger=ledger)}
    return out
