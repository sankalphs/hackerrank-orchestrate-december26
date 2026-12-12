# Merged plan (Phase 2)

Sources: main agent (Opus 5.5) plan, Fable 5.2 plan, Astra 6.3 plan.

## 0. Constraints that changed the plan

- The Anthropic key has no credit. The user chose to go on without Claude.
  All runs use the three other providers. Claude rows in the ablation tables are "not run".
- Models: `deepseek/deepseek-v4.1-flash-1017-free` (TokenRouter, free), `subq-savant-1.4` (SubQ, $0.10/$0.50 per MTok),
  `meta/muse-ember-1.1` (ZenMux, $0.07/$0.35 per MTok, native video/audio).
  All three do OpenAI-style function calling. All three read images. Only muse-ember reads video.
- Cost is no longer the binding limit. Latency, rate limits and reliability are. This makes
  multi-sample and multi-model ideas cheap to test.
- The user forbids a fully deterministic solution. The deterministic solver exists only as an ablation
  baseline and as a check. It never writes the submitted plan.

## 1. Architecture (all three plans agree)

```
code/
  main.py              CLI: run agent over a CSV -> output.csv, traces, usage ledger
  agent/tools.py       deterministic tools over SQLite, as_of cutoff enforced inside
  agent/media.py       cached media cards (muse-ember native video + image), targeted frame questions
  agent/llm.py         one OpenAI-compatible client for the 3 providers, usage ledger
  agent/loop.py        tool loop; the model picks tools and order; ends with submit_plan
  agent/verifier.py    hard checks + schema validation; feedback goes back to the agent
  agent/prompts.py     system prompt variants
  eval/score.py        gold scorer for the 37 samples (composite 0-100)
  eval/judge.py        reference-free checks + LLM judge for the 500 scored cases
  eval/ablate.py       runs variants, writes tables
  evaluation/          evaluation.md, usage_report.md
```

## 2. Tools (merged list)

| Tool | Source | Notes |
|---|---|---|
| `get_case` | Fable | request row, dates, budget, metric, operator, limit |
| `get_brief` | all | brief markdown; request budget overrides brief budget |
| `list_scopes` | all | case scopes with eligibility, caps, all dimensions incl. language |
| `query_performance` | all | per scope or ad: deliveries + outcome + secondary rows visible at `as_of`, with derived metrics; pending rows show `settles_on` |
| `get_delivery` | Fable | any delivery by ID (peer and reference deliveries live in null-case scopes) |
| `get_limits` | all | every limit version with reason text; rows effective after `as_of` or after deadline are flagged |
| `get_ab_tests` | all | arms, deliveries, changed element, held-fixed text, per-arm metrics |
| `get_video_segments` | Fable | segment bounds, playbacks, CTA clicks per 100 playbacks |
| `inspect_creative` | all | copy, CTA, cached media card, optional targeted question to a vision model |
| `calc` | all | safe arithmetic; returns a claim ID (enables the claim-ledger idea) |
| `check_plan` | all | verifier dry run |
| `submit_plan` | Fable | final answer; verifier runs; up to 2 revisions on failure |

Rows with `reported_on > as_of` are hidden by default (inclusive cutoff, as in case_01).
The agent picks which visible row version controls (signed vs provisional, replacement snapshots)
by reading the text. Tools never pick the "latest" or "minimum" for it.

## 3. Verifier (hard checks)

- Sum of allocations <= budget; `unallocated` = budget - sum (rollout only).
- Each funded scope belongs to the case, is eligible, and per-scope totals stay <= scope cap (ads share it).
- Each (ad, scope) allocation <= the ad limit effective at `as_of`.
- No funded ad has a failing, pending or unavailable secondary (unless the request authorises a bound).
- Every evidence ID exists and is visible at `as_of`. Metric values match a recomputation from cited rows.
- Proposed test: `estimated_cost_usd` = arms x price + fees; `available_for_test_usd` = balance after rollout; `fits_budget` consistent.
- Schema: the eight columns, every `_json` cell is an array of objects with the documented keys.

## 4. Evaluator

- Gold scorer (samples): allocation 35, decision metrics 20, comparisons 15, evidence 15,
  creative 5, numeric fact recall 10 (numbers in gold rationale/finding found in ours).
  Report the 30 templated samples (case_01-30) and the 7 small samples (case_31-35, 636, 637) apart.
- Reference-free (scored set): verifier pass, evidence visible at cutoff, metric recompute,
  LLM judge verdict PASS / REVIEW / FAIL with reasons. One verdict per case in `evaluation.md`.
- Metamorphic twins (Astra + Fable): shift `as_of`, flip eligibility, lower a cap; the plan must move.

## 5. Ablations (Phase 4)

a. Model: deepseek-flash, subq-savant, muse-ember (Claude Opus/Sonnet/Haiku: not run, no credit).
b. Approach: deterministic solver / hybrid (solver candidate + LLM edits and writes prose) / agentic.
   Retrieval: on-demand tools vs full evidence pack in the prompt vs one SQL tool (Fable "code-as-action").
   Prompt: short vs rules-rich. Tool set: minimal vs full. Multimodal on/off. Verifier+retry on/off.
c. Remove one component: verifier, calc, media, cutoff filter in tools, rules in prompt, limits tool.
d. Bold ideas, one arm each:
   1. Shadow solver tripwire (Fable): disagreement with the greedy solver forces a "justify or revise" turn.
   2. Cross-model vote (Fable "triple vote", adapted): 3 cheap agents, majority on allocations, else escalate.
   3. Self-written playbooks (Fable): a strong run writes per-question-family cards served by `get_playbook`.
   4. Claim ledger (Fable): every number in prose must match a `calc` claim.
   5. Adversarial CFO critic (Fable + Astra): a second model must find one violated limit or uncited claim.
   6. Blind creative review (Astra): describe media before seeing performance.
   7. Decision-reversal question (Astra): agent states the smallest fact change that flips the plan.
   8. Identity masking (Astra): rename ads/scopes; the plan must not change (robustness check).
   9. Evidence compression (Astra): raw rows vs compact cards (retrieval arm).
   10. Leak canary (Fable): future rows shown with a flag instead of hidden; count cited future IDs.

Noise rule: n = 37. One-case gaps are noise. Change one factor from one baseline. Repeat finalists.

## 6. Data traps to cover in prompt rules and tests

Future rows; superseded snapshots ("signed review replacing the cumulative snapshot"); limit versions
(provisional / signed / revised after cutoff); ineligible winners; peer and reference deliveries;
misattribution decoys (planning-deck rows); A/B arms that change several elements; funnel vs outcome rows;
`>=` operators; net value per dollar; incentive costs; zero budgets that still need a test;
worst-case bounds when the request authorises them; test cost and timing vs deadline.
