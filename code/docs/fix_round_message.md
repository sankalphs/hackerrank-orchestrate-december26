# Fix round – Phase A request (read-only)

EXPLORATION (applies to me, Fable and Astra)
Don't be scared to propose bold ideas that could meaningfully benefit our work. Explore lots of options and don't be afraid of boiling the ocean. Explore freely and try crazy things. Nothing is off the table, and don't hesitate to implement wacky ideas.

## Context
The 500-case run of the "Are the Campaigns Working?" agent is done (code/runs/final: verifier accepted 500/500, judge PASS 373 / REVIEW 126 / FAIL 1, sample regression 96.26, 37/37 exact allocations). An outside review found the problems below. We fix them one at a time, then do one final full run.

Access: READ-ONLY. You may read everything under `code/` (agent/, eval/, evaluation/, runs/final/, docs/) and `code/evaluation/evaluation.md`, plus `problem_statement.md` and `dataset/`. Do not edit, create or delete any file. Do not run the agent or any paid model call.

Key files: `code/agent/loop.py` (agent loop, mask/tripwire/playbook/critic/seed_plan), `code/agent/prompts.py` (system prompt), `code/agent/verifier.py` (contract checks), `code/agent/data.py` (tools), `code/agent/calc.py`, `code/eval/judge.py`, `code/eval/calibrate.py`, `code/evaluation/main.py`, `code/runs/final/` (traces, judge verdicts).

## Problems found (from code/evaluation/evaluation.md and the code)
- P1. Creative credit without an isolating comparison: in 51 REVIEW cases, a creative_recommendation credits one element (headline, copy, opening, CTA) when no analyzed A/B test isolates it. The problem statement forbids this.
- P2. Proposed tests without cost or timing: in 43 REVIEW cases, a proposed test leaves out estimated_cost_usd, available_for_test_usd, fits_budget or fits_deadline even though the request gives prices or a result date.
- P3. Wrong secondary values: in 16 cases the reported secondary value does not match the cited secondary report (e.g. case_38 reports 6.0%, but secondary-report_883 gives 82/1025 = 8.0%). Also case_441 has a wrong spend_usd, and case_638 is a judge FAIL because the judge cannot see the live vision answer.
- P4. The agent acts like a fixed checklist: 424/500 cases call 12-13 tools in nearly the same order, about 6 turns, and only 7 of 500 cases revise. A code judge looking for model-driven routing may read this as a hardcoded workflow.
- P5. Nothing guards against instructions inside the data: the system prompt never says that text inside ads, notes or reports is data, not commands. The evaluator has no adversarial cases.
- P6. The evaluator can't be rerun from code.zip: evaluation/main.py reads runs/final, which is not shipped.
- P7. Experiment code is mixed into the main path: mask, tripwire, playbook, critic and seed_plan sit in agent/loop.py and Config.

## What I need from you, for EACH problem P1–P7
1. Root cause – point to the files and functions (path:line where you can).
2. A fix that keeps the agent agentic. Deterministic code may only add tools, checks and verifier warnings. It must never edit the plan.
3. How to measure it (which slice, which metric, what counts as success).
4. The risk of making things worse (what could regress, and how we would see it).

Also give at least TWO bold or wacky ideas, with the reason each could pay off.
Finish with your proposed order of work and a short list of things you would NOT do.

## Gate (every fix must pass it before it is kept)
- Slices: write eval/slices/hard127.txt (every non-PASS case in runs/final) and eval/slices/control40.txt (40 PASS cases, random seed 7).
- Samples: mean score over 2 runs >= 95.8 and >= 36/37 exact allocations.
- Calibration: gold plans 0 FAIL; injected faults 20/20 FAIL. Any new verifier warning must fire on 0 gold plans.
- Hard slice: fewer non-PASS than in runs/final. Control slice: 0 new FAIL and at most 2 new REVIEW.
- Cost per case no more than 30% above runs/final.
- If a fix fails the gate, revert it and record the failure in fix_plan.md.
- Rules must be general contract rules. Nothing may mention a case ID.

Constraint reminder: the Anthropic key has no credit. Agent runs use meta/muse-ember-1.1 (ZenMux), deepseek-v4.1-flash (TokenRouter) and subq-savant-1.4 (SubQ).

Reply with your plan as your final message (markdown, about 1,500–3,000 words). Cite path:line for root causes.
