EXPLORATION
Don't be scared to propose bold ideas that could meaningfully benefit our work. Explore lots of options and don't be afraid of boiling the ocean. Explore freely and try crazy things. Nothing is off the table, and don't hesitate to implement wacky ideas.

---

# Phase 5: final call on the design

This continues your Phase 1 plan in this same chat. Below: (1) the merged plan from Phase 2, (2) the full Phase 4 ablation results with raw numbers, costs, tokens and failures, (3) the Phase 3 web research, (4) my recommendation, and (5) the questions I need you to answer. Constraint update: the Anthropic key has no credit, so the agent runs on ZenMux muse-ember-1.1, SubQ savant-1.4 or TokenRouter DeepSeek v4.1 flash. JEV (TypeSafe) and ScaleDown keys were obtained and tested.

---

# (1) Merged plan (code/docs/merged_plan.md)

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


---

# (2) Phase 4 results (code/docs/phase4_results.md)

# Phase 4 results: tests and ablations

Date: 2026-12-12. Code: `code/eval/ablate.py`, `devjudge.py`, `jev_exp.py`, `vote.py`, `tables.py`. Raw data: `code/runs/ablation/<variant>/` (results.jsonl, ledger.jsonl, traces/, summary.json). Full raw tables: `code/docs/ablation_table.md` (samples, 20 columns) and `code/docs/dev_table.md` (dev slice).

## How to read the numbers

- **Sample score (0-100)** compares each plan with `dataset/sample_output.csv`: allocation 35 (pair F1 0.4 + amount L1 0.4 + unallocated 0.2), decision metrics 20, comparisons 15, evidence 15, creative 5, facts 10. Gold self-score is >= 97.5. "Exact" = all ad/scope/amount pairs equal the gold.
- **Samples are near saturated.** Greedy gets 36/37 exact. The scored set has rule types the samples lack (account notes, blocks, "require at least N", test cost per arm, projected/unavailable/partial_window statuses).
- **Noise.** Three runs of the same config (base, v3 prompt, muse): 96.82, 96.16, 96.93. Mean 96.64, SD 0.42, range 0.77. Treat any gap < 1.0 point as noise.
- **Prompt versions.** v1 = first prompt (m_* rows without suffix). v2 = evidence rule rewritten (base, hybrid, r_*, p_*, t_*, no_*, x_* rows without suffix). v3 = v2 + one rule: "a check the request asks you to run on booked choices is a finding, not a funding gate" (rows with `_v3`, `_v3r2`, `_v3r3`, `x_compress`, all `_dev` rows). Compare rows only inside one version. v3 was written after reading the case_28 gold, so v3 sample scores are in-sample for case_28. The v3 wording occurs in no scored case; a check of 7 scored "one more block" cases showed no gate relaxed.
- **Dev slice.** 30 stratified scored cases (`code/runs/devslice.txt`). No gold. Each plan gets the verifier, a "cited but never retrieved" check and a SubQ judge (0-2 per axis; PASS/REVIEW/FAIL). The judge pack was missing client copy and media cards in the first pass; it was fixed and every dev row was re-judged. The judge is noisy and can be wrong (case_139: it counts past spend against a booking cap, which the sample gold does not do).
- **Cost** = sum of billed or estimated provider cost in the run ledger (37 cases). DeepSeek is free; its cost is the muse vision calls only. Claude: the key has no credit, so no Claude arm ran.

## (a) Model choice

| Model | Prompt | Score | Exact /37 | Evidence part | Cost (37) | Tokens in / out | s per case | Status |
|---|---|---|---|---|---|---|---|---|
| Claude Opus 5.5 | - | - | - | - | - | - | - | not run (API key has no credit) |
| Claude Sonnet 5.5 | - | - | - | - | - | - | - | not run (API key has no credit) |
| Claude Haiku 5.5 | - | - | - | - | - | - | - | not run (API key has no credit) |
| meta/muse-ember-1.1 | v3 (3 runs) | 96.64 (SD 0.42) | 36, 36, 37 | 0.90 | 0.198 | 2.26M / 0.43M | 55 | ran |
| deepseek-v4.1-flash (free) | v3 | 94.05 | 37 | 0.87 | 0.037 | 4.35M / 0.78M | 594 | ran |
| subq-savant-1.4 | v3 | 93.97 | 35 | 0.86 | 0.548 | 2.73M / 0.85M | 283 | ran |
| meta/muse-ember-1.1 | v1 | 89.99 | 37 | 0.48 | 0.201 | 2.61M / 0.45M | 64 | ran |
| deepseek-v4.1-flash | v1 | 90.36 | 37 | 0.59 | 0.024 | 4.08M / 0.72M | 577 | ran |
| subq-savant-1.4 | v1 | 90.34 | 34 | 0.61 | 0.525 | 2.85M / 0.81M | 241 | ran (3 cases first lost to SubQ HTTP 429 concurrency limit; re-run) |

Only muse-ember read our mp4 files natively (timestamps matched the segment table). Media cards for 77 files cost $0.038 once; 3 media files are missing in the dataset.

## (b) Approach, retrieval, prompt, tools, multimodal, verifier (muse, v2 unless noted)

| Variant | What changes | Score | Exact | Cost | s/case | Note |
|---|---|---|---|---|---|---|
| base (v2) | agentic, full tools, full prompt, verifier, calc, media, cutoff filter | 94.43 | 35 | 0.229 | 67 | v2 base looks like a low draw (several remove-one arms beat it) |
| deterministic | greedy solver, no LLM | 87.92 | 36 | 0 | - | small cases 76.34; facts 0.73 |
| hybrid (v2) | greedy plan given to the agent as a seed | 96.80 | 36 | 0.230 | 73 | |
| hybrid_v3 | same, v3 | 97.74 | 37 | 0.207 | 60 | +1.1 over base v3 mean (about 2.6 SD), n=1 run |
| r_pack | whole evidence pack in the first message, no retrieval tools | 96.35 | 36 | 0.238 | 66 | fewest turns (4.2) |
| r_sql | read-only SQL tool instead of named tools | 92.86 | 35 | 0.363 | 100 | 9.1M input tokens, 12 turns |
| p_short | short prompt (no 11 decision rules) | 90.68 | 36 | 0.246 | 75 | metrics part drops to 0.83 |
| t_minimal | minimal tool set | 93.49 | 35 | 0.143 | 48 | case_34 (zero budget) failed: 34 get_limits calls, hit 40-turn cap |

## (c) Remove one component (muse, v2; compare with base v2 = 94.43)

| Variant | Score | Exact | Cost | Note |
|---|---|---|---|---|
| no_verifier | 95.44 | 36 | 0.191 | dev slice: 2 FAIL (case_138 scope cap exceeded by rollout + test; case_139) |
| no_media | 96.26 | 36 | 0.198 | creative part 0.91 |
| no_calc | 96.26 | 36 | 0.194 | |
| no_cutoff_filter | 95.85 | 35 | 0.228 | 31/37 cases have post-cutoff rows; 0 plans cited one (leak canary) |

No removal hurts the sample score beyond noise. The samples cannot show the value of guards whose job is rare failures. Verifier use: agents call `check_plan` on their own (42 calls in 37 sample cases); verifier-forced revisions happen in 0-2 cases per run.

## (d) Bold and wacky ideas

| Idea (source) | Variant | Score | Exact | Cost | s/case | Result |
|---|---|---|---|---|---|---|
| Shadow-solver tripwire (Fable) | x_tripwire (v2) / x_tripwire_v3 | 96.40 / 96.65 | 37 / 37 | 0.239 / 0.200 | 78 / 58 | when the plan differs from greedy, the agent must re-check once and keep or change its own plan |
| Self-written playbooks (Fable) | x_playbook (v2) | 97.00 | 37 | 0.193 | 62 | SubQ distils gold examples into rules; cross-fit (no case sees its own gold) |
| Decision reversal (Astra) | x_reversal (v2) | 96.26 | 37 | 0.233 | 70 | agent argues the opposite before submit |
| Claim ledger (Fable) | x_claim_ledger (v2) | 95.16 | 35 | 0.239 | 64 | numbers must come from calc claims |
| Identity masking (Astra) | x_mask (v2) | 95.00 | 35 | 0.220 | 62 | IDs renamed; also a metamorphic ID-invariance check (no real change) |
| Cross-provider CFO critic (Fable, Astra) | x_critic (v2) | 94.93 | 35 | 0.368 | 163 | SubQ reviews plan; +60% cost, 2.4x time |
| Blind creative review (Astra) | x_blind_creative (v2) | 94.49 | 36 | 0.218 | 63 | creative part fell to 0.84 |
| Cross-model vote (Fable) | x_vote_models | 89.99 | 37 | 0.751 | - | not a real vote test: it copies the muse plan (v1) on ties; the models differed on SubQ's 3 misses |
| Same-model triple vote | x_vote_muse (base_v3 + hybrid_v3 + tripwire_v3) | 97.19 | 37 | 0.609 | - | 3x cost; only the allocation is voted |
| Evidence compression: ScaleDown CDM | x_compress (v3) | 97.15 / 97.28 | 37 / 37 | ~0.20 per run | 83 | two runs ran at once by accident; scored separately. Agent tokens not reduced (2.37M vs 2.28M). "auto" rate leaves JSON unchanged; fixed rate 0.6 truncates (kept 27/72 numbers, 7/21 IDs in a probe) and the agent re-fetches |
| JEV as decider (Phase 3) | x_jev decider | per-scope accuracy 0.838 (68 scopes) | - | 0.047 total | 0.68 s per call | greedy 1.000 on the same labels; JEV is weak where several records must be combined, as its paper says |
| JEV as escalation router (Phase 3) | x_jev router | AUROC 0.751 on 26 wrong vs 40 correct sample plans | - | (in 0.047) | 0.68 | at threshold 0.44 it flags 77% of wrong plans and 27.5% of correct plans |
| Leak canary (Fable) | analysis of no_cutoff_filter | 0 of 31 cases cited a post-cutoff record | - | 0 | - | the prompt rule alone held; the filter stays as defense in depth |
| Code-as-action SQL (Fable) | r_sql | 92.86 | 35 | 0.363 | 100 | worse and 4x tokens |
| Counterfactual twins (Astra), metamorphic evals (Fable) beyond ID masking | - | - | - | - | - | not run: needs a perturbed-case generator with its own oracle; ID-masking covers one metamorphic relation |

## Dev slice (30 scored cases, muse, v3, re-judged with creative-aware pack)

| Variant | PASS | REVIEW | FAIL | Evidence | Reasoning | Decision | Same alloc as greedy | Agent cost | Agent tokens in / out |
|---|---|---|---|---|---|---|---|---|---|
| deterministic | 5 | 20 | 5 | 1.50 | 1.13 | 1.57 | 30 | 0 | 0 |
| base | 20 | 9 | 1 | 2.00 | 1.67 | 1.93 | 24 | 0.151 | 1.49M / 0.35M |
| hybrid | 23 | 6 | 1 | 1.97 | 1.80 | 1.87 | 23 | 0.143 | 1.53M / 0.34M |
| x_tripwire | 23 | 6 | 1 | 2.00 | 1.80 | 1.93 | 24 | 0.168 | 1.78M / 0.40M |
| x_playbook | 23 | 5 | 2 | 1.87 | 1.83 | 1.83 | 23 | 0.144 | 1.98M / 0.33M |
| no_verifier | 21 | 7 | 2 | 1.97 | 1.73 | 1.83 | 24 | 0.131 | 1.17M / 0.32M |

Judge cost about $0.14 per 30 cases. FAIL cases:
- deterministic: case_164, 293, 308, 346, 518 (it ignores request rules such as account notes and pending audits).
- base, x_tripwire: case_121. A proposed test is marked `fits_budget=true`, but it needs $54 while only $39 of the scope cap remains after rollout. The verifier does not check this yet.
- hybrid, x_playbook: case_189. The latest audit of ad_140 is pending and the request says "defer that ad and use the settled alternative" (ad_139). Both funded ad_140. x_playbook has no seed, so this is not evidence about the seed. n=1.
- x_playbook, no_verifier: case_138 (rollout + test exceed the shared scope cap).
- no_verifier: case_139 (judge counts past spend against the cap; likely a judge error).

Agent variants pick the same allocation in 29/30 dev cases. They differ from greedy in 6-7 cases, and in those the judge fails greedy 5 times. base, hybrid, x_tripwire and x_playbook are tied within the judge's noise.

## Failures and fixes found by the ablations

- case_28 (all v2 arms but tripwire/playbook/reversal): request "for each booked cohort, test whether a second substitution would still meet the limit" was treated as a gate, so nothing was booked. Gold books both. Fixed by the v3 rule.
- SubQ HTTP 429 "Concurrent requests limit exceeded": retries raised from 6 to 9.
- SubQ judge returned empty content in 8 of 180 judgements: judge now retries with a larger token budget.
- t_minimal case_34: tool loop to the 40-turn cap.
- x_playbook gave scored cases no playbook (keys were sample IDs): fixed with an all-samples playbook.

## Total Phase 4 spend

$9.80 across all runs: ZenMux/muse $7.20, SubQ $2.55 (incl. judges and critic), TypeSafe JEV $0.05, ScaleDown $0, TokenRouter/DeepSeek $0. Exact per-run cost is in each `ledger.jsonl`.


---

## Raw sample table (code/docs/ablation_table.md)

| variant | n | score | score_templated | score_small | exact_alloc | p_alloc | p_metrics | p_comparisons | p_evidence | p_creative | p_facts | hard_error_cases | failed | calls | tokens_in | tokens_out | cost_usd | mean_turns | mean_case_s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| base | 37 | 94.43 | 94.0 | 96.3 | 35 | 0.96 | 0.97 | 0.93 | 0.87 | 0.85 | 1.0 | 0 | 0 | 248 | 2453988 | 482426 | 0.2292 | 6.68 | 67.03 |
| base_v3 | 37 | 96.82 | 96.57 | 97.9 | 36 | 0.99 | 0.96 | 0.98 | 0.91 | 0.91 | 0.99 | 0 | 0 | 237 | 2255155 | 432588 | 0.2015 | 6.41 | 55.7 |
| base_v3r2 | 37 | 96.16 | 95.74 | 97.97 | 36 | 0.98 | 0.95 | 0.97 | 0.9 | 0.92 | 1.0 | 0 | 0 | 239 | 2372900 | 456077 | 0.1978 | 6.41 | 54.98 |
| base_v3r3 | 37 | 96.93 | 96.71 | 97.87 | 37 | 1.0 | 0.97 | 0.98 | 0.89 | 0.92 | 1.0 | 0 | 0 | 244 | 2278587 | 429717 | 0.1931 | 6.54 | 55.46 |
| deterministic | 37 | 87.92 | 90.62 | 76.34 | 36 | 1.0 | 0.86 | 0.81 | 0.81 | 0.81 | 0.73 | 0 | 0 | 0 | 0 | 0 | 0 | None | None |
| hybrid | 37 | 96.8 | 96.55 | 97.89 | 36 | 0.97 | 0.99 | 0.98 | 0.91 | 0.94 | 0.99 | 0 | 0 | 244 | 2867220 | 472726 | 0.2298 | 6.46 | 73.28 |
| hybrid_v3 | 37 | 97.74 | 97.91 | 96.97 | 37 | 1.0 | 0.98 | 0.99 | 0.9 | 0.97 | 0.99 | 0 | 0 | 230 | 2820745 | 442859 | 0.2067 | 6.22 | 59.67 |
| m_deepseek | 37 | 90.36 | 88.94 | 96.4 | 37 | 1.0 | 0.97 | 0.85 | 0.59 | 0.85 | 1.0 | 0 | 0 | 340 | 4082207 | 718017 | 0.0244 | 7.68 | 577.02 |
| m_deepseek_v3 | 37 | 94.05 | 93.24 | 97.48 | 37 | 1.0 | 0.93 | 0.89 | 0.87 | 0.83 | 1.0 | 0 | 0 | 373 | 4346688 | 778514 | 0.0372 | 7.81 | 593.62 |
| m_muse | 37 | 89.99 | 88.4 | 96.8 | 37 | 1.0 | 0.95 | 0.95 | 0.48 | 0.91 | 0.99 | 0 | 0 | 266 | 2609978 | 447821 | 0.2012 | 6.92 | 64.43 |
| m_subq | 37 | 90.34 | 88.72 | 97.24 | 34 | 0.98 | 0.95 | 0.91 | 0.61 | 0.85 | 1.0 | 0 | 0 | 333 | 2853068 | 805188 | 0.5251 | 7.51 | 241.24 |
| m_subq_v3 | 37 | 93.97 | 93.25 | 97.07 | 35 | 0.98 | 0.95 | 0.92 | 0.86 | 0.84 | 1.0 | 0 | 0 | 334 | 2734469 | 850871 | 0.5484 | 7.57 | 283.13 |
| no_calc | 37 | 96.26 | 96.13 | 96.83 | 36 | 0.98 | 0.97 | 0.97 | 0.9 | 0.88 | 1.0 | 0 | 0 | 190 | 1538807 | 442816 | 0.1942 | 5.08 | 59.68 |
| no_cutoff_filter | 37 | 95.85 | 95.33 | 98.11 | 35 | 0.99 | 0.97 | 0.95 | 0.89 | 0.85 | 1.0 | 0 | 0 | 246 | 2534661 | 524362 | 0.2278 | 6.59 | 71.65 |
| no_media | 37 | 96.26 | 96.19 | 96.57 | 36 | 0.97 | 0.97 | 0.98 | 0.9 | 0.91 | 1.0 | 0 | 0 | 237 | 2158998 | 426321 | 0.1983 | 6.41 | 57.85 |
| no_verifier | 37 | 95.44 | 94.97 | 97.47 | 36 | 0.97 | 0.98 | 0.93 | 0.9 | 0.85 | 1.0 | 0 | 0 | 208 | 1890197 | 399425 | 0.191 | 5.51 | 56.86 |
| p_short | 37 | 90.68 | 89.03 | 97.71 | 36 | 0.97 | 0.83 | 0.89 | 0.83 | 0.88 | 1.0 | 0 | 0 | 262 | 2459267 | 558355 | 0.2461 | 6.95 | 74.61 |
| r_pack | 37 | 96.35 | 96.04 | 97.69 | 36 | 0.97 | 0.98 | 0.97 | 0.91 | 0.88 | 1.0 | 0 | 0 | 183 | 2185965 | 501676 | 0.2376 | 4.16 | 65.62 |
| r_sql | 37 | 92.86 | 91.89 | 97.0 | 35 | 0.96 | 0.94 | 0.89 | 0.86 | 0.83 | 1.0 | 0 | 0 | 523 | 9116839 | 632724 | 0.3628 | 11.95 | 99.93 |
| t_minimal | 37 | 93.49 | 96.18 | 81.96 | 35 | 0.95 | 0.94 | 0.97 | 0.86 | 0.87 | 0.97 | 1 | 1 | 218 | 1393314 | 329193 | 0.1432 | 5.89 | 47.64 |
| x_blind_creative | 37 | 94.49 | 93.85 | 97.24 | 36 | 0.99 | 0.96 | 0.89 | 0.89 | 0.84 | 0.99 | 0 | 0 | 272 | 2678181 | 466579 | 0.2176 | 7.27 | 63.36 |
| x_claim_ledger | 37 | 95.16 | 94.62 | 97.45 | 35 | 0.96 | 0.98 | 0.96 | 0.88 | 0.89 | 1.0 | 0 | 0 | 247 | 2537712 | 506385 | 0.2391 | 6.68 | 64.26 |
| x_compress | 37 | 97.28 | 97.0 | 98.47 | 37 | 1.0 | 0.97 | 0.98 | 0.91 | 0.91 | 1.0 | 0 | 0 | 765 | 5460321 | 1366498 | 0.4073 | 7.0 | 85.07 |
| x_critic | 37 | 94.93 | 94.23 | 97.96 | 35 | 0.96 | 0.98 | 0.94 | 0.89 | 0.89 | 1.0 | 0 | 0 | 292 | 2910857 | 707830 | 0.3675 | 6.78 | 162.54 |
| x_mask | 37 | 95.0 | 94.66 | 96.47 | 35 | 0.96 | 0.98 | 0.94 | 0.9 | 0.84 | 1.0 | 0 | 0 | 244 | 2384099 | 474811 | 0.2201 | 6.51 | 61.81 |
| x_playbook | 37 | 97.0 | 96.61 | 98.65 | 37 | 1.0 | 0.95 | 0.98 | 0.9 | 0.95 | 1.0 | 0 | 0 | 274 | 2562143 | 437298 | 0.1926 | 7.32 | 61.94 |
| x_reversal | 37 | 96.26 | 95.88 | 97.91 | 37 | 1.0 | 0.97 | 0.95 | 0.88 | 0.9 | 1.0 | 0 | 0 | 251 | 2463330 | 513194 | 0.2332 | 6.49 | 69.79 |
| x_tripwire | 37 | 96.4 | 96.12 | 97.59 | 37 | 1.0 | 0.97 | 0.95 | 0.89 | 0.89 | 1.0 | 0 | 0 | 260 | 2620227 | 506049 | 0.2387 | 6.81 | 78.25 |
| x_tripwire_v3 | 37 | 96.65 | 96.73 | 96.27 | 37 | 1.0 | 0.97 | 0.97 | 0.89 | 0.9 | 1.0 | 0 | 0 | 237 | 2378205 | 435764 | 0.2002 | 6.41 | 57.82 |
| x_vote_models | 37 | 89.99 | 88.4 | 96.8 | 37 | 1.0 | 0.95 | 0.95 | 0.48 | 0.91 | 0.99 | 0 | 0 | 939 | 9545253 | 1971026 | 0.7507 | 6.92 | 64.43 |
| x_vote_muse | 37 | 97.19 | 97.02 | 97.9 | 37 | 1.0 | 0.96 | 0.98 | 0.91 | 0.91 | 0.99 | 0 | 0 | 704 | 7454105 | 1311211 | 0.6085 | 6.35 | 54.52 |


---

## Raw dev-slice table (code/docs/dev_table.md)

| variant | n | PASS | REVIEW | FAIL | judge_evidence | judge_reasoning | judge_decision | hard_error_cases | warnings_per_case | agree_greedy | agent_cost_usd | agent_tokens_in | agent_tokens_out | judge_cost_usd |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| base_dev | 30 | 20 | 9 | 1 | 2.0 | 1.67 | 1.93 | 0 | 0.0 | 24 | 0.1505 | 1492192 | 348069 | 0.147 |
| deterministic_dev | 30 | 5 | 20 | 5 | 1.5 | 1.13 | 1.57 | 0 | 0.0 | 30 | 0 | 0 | 0 | 0.105 |
| hybrid_dev | 30 | 23 | 6 | 1 | 1.97 | 1.8 | 1.87 | 0 | 0.03 | 23 | 0.1432 | 1529355 | 344669 | 0.1459 |
| no_verifier_dev | 30 | 21 | 7 | 2 | 1.97 | 1.73 | 1.83 | 0 | 0.0 | 24 | 0.1311 | 1169840 | 322027 | 0.1411 |
| x_playbook_dev | 30 | 23 | 5 | 2 | 1.87 | 1.83 | 1.83 | 0 | 0.07 | 23 | 0.144 | 1982576 | 328278 | 0.1336 |
| x_tripwire_dev | 30 | 23 | 6 | 1 | 2.0 | 1.8 | 1.93 | 0 | 0.0 | 24 | 0.1681 | 1784310 | 400858 | 0.1672 |


---

# (3) Web research (code/docs/research.md)

# Phase 3 web research (2026-12-12)

Sources are mostly secondary (aggregators, blogs, arXiv listings that could not all be verified).

## Decision models: TypeSafe JEV
- JEV is a "System 1" decision model: it maps state to a typed choice with probabilities in one forward pass. It does not write text. ([arXiv 2610.02267](https://arxiv.org/pdf/2610.02267))
- Proposed role: fast router inside agent harnesses (which model, whether to call a tool, escalate, cache).
- Limits: "What Can't Jev Decide?" finds it decides what one record says, not what several records imply together. ([arXiv 2610.24929](https://arxiv.org/pdf/2610.24929))
- "When Jev Helps and Hurts": delegating a decision helps one host model and hurts another; the gain depends on which decision point is delegated. ([arXiv 2611.39088](https://arxiv.org/pdf/2611.39088))
- Price ~$0.042 per M input tokens, output free; access via TypeSafe waitlist, Vercel AI Gateway or Cloudflare Workers AI. ([eesel](https://www.eesel.ai/blog/typesafe-jev-pricing), [aimlapi docs](https://docs.aimlapi.com/api-references/decision-models/typesafe/jev))
- Fit for us: our decisions need several records together (outcome + secondary + limit + cap + cutoff), which is the documented weak spot. Plausible narrow use: an escalation router (accept vs re-run with another model). Tested 2026-12-12 with a TypeSafe key (`POST https://api.typesafe.ai/v1/systemone`, model `jev-latest` = jev-1.14.0): as decider 0.838 per-scope accuracy vs greedy 1.000; as router AUROC 0.751 (see phase4_results.md).

## ScaleDown CDM (constrained decoding models)
- Small task-specific models for classify, extract, summarize, decisions and compress; launched 2026-10-13; free through December 2026. ([aiposthub](https://www.aiposthub.com/scaledown-cdm-specialized-agent-tasks/), [Plain English test](https://ai.plainenglish.io/scaledown-cdms-fast-cheap-classify-extract-and-summarize-models-tested-a347075a8429))
- API: `https://api.scaledown.xyz`, `x-api-key` header; LiteLLM routes classify/extract/decisions/compress. ([LiteLLM docs](https://docs.litellm.ai/docs/providers/scaledown))
- Fit for us: `compress` could shrink tool results (token efficiency); `extract` could pull rule parameters (block prices, per-arm minimums, reporting lags) out of limit reasons and questions. Tested 2026-12-12 (compress only; `POST /compress/raw/`, response under `results`): rate "auto" leaves JSON tool output unchanged; fixed rate 0.6 truncates and drops most numbers and IDs. Extract/classify native request bodies are undocumented (OpenAPI spec 404), so not tested.

## Available models
- subq-savant-1.4: $0.10 / $0.50 per M tokens, cached input $0.01, 4M-token context. ([OpenCode data](https://opencode.ai/data/subquadratic/subq-savant-1-4.md), [letsdatascience](https://letsdatascience.com/news/subquadratic-releases-subq-savant-with-4-million-token-conte-706c4738))
- meta/muse-ember-1.1: $0.07 / $0.35 per M tokens, 1M context, text/image/audio/video/PDF input. ([cryptobriefing](https://cryptobriefing.com/meta-muse-ember-1-1-pricing-business-tasks/), [letsdatascience](https://letsdatascience.com/news/meta-releases-muse-ember-11-with-30-lower-token-prices-3861be25))
- deepseek-v4.1-flash (1017 checkpoint): tool calling and image input supported; no checkpoint-specific benchmarks found. ([vLLM recipe](https://recipes.vllm.ai/deepseek-ai/DeepSeek-V4.1-Flash), [Merge](https://docs.merge.dev/merge-gateway/models/details/deepseek-deepseek-v4-1-flash))
- Measured here: all three do OpenAI-style function calling; all read images; only muse-ember read our mp4 files (native video with audio, timestamps matched the segment table).

## Verifier and retry loops
- Verifier feedback and structured retries show gains, mostly in controlled studies: self-healing orchestrator 98.8% vs 94.5% retry-only ([alphaxiv 2606.01416](https://www.alphaxiv.org/abs/2606.01416)); pre-execution checks such as IBM SPARC ([arXiv 2603.15473](https://arxiv.org/html/2603.15473v1)); structured reflection for tool calls ([arXiv 2509.18847](https://arxiv.org/html/2509.18847v2)).
- Design takeaway used here: the verifier returns specific, record-cited violations; the agent revises; warnings are "fix or justify", not silent repairs.


---

# (4)-(5) Recommendation and questions

## My recommendation (Claude Opus 5.5, orchestrator)

1. **Model: meta/muse-ember-1.1 for the agent.** On the same v3 prompt it scores 96.64 (3 runs, SD 0.42) vs DeepSeek 94.05 and SubQ 93.97. That gap is more than 5 SD. It is also 5x faster than SubQ and 10x faster than DeepSeek, costs about $0.0054 per case, and is the only model that reads our mp4 files. Claude could not be tested (no credit).
2. **Design: agentic loop (base v3) + shadow-solver tripwire.** The agent chooses tools, order and decision. Greedy never proposes a plan to it; it only triggers one "re-check" message when the submitted allocation differs, and the agent keeps or changes its own plan. Tripwire ties for best on the dev slice (23 PASS, 1 FAIL) and has 37/37 exact on samples in both versions.
3. **Not hybrid as the final design.** Its sample lead (+1.1, one run) is about 2.6 SD and it ties on the dev slice. A seeded plan lets deterministic code propose the decision, which the user's design rule forbids.
4. **Keep the verifier, calculator, media cards plus live inspection, and cutoff filter.** Each is cheap. None shows harm. The verifier and filter guard rare failures that the saturated samples cannot show (dev: no_verifier has 2 FAIL, one a scope-cap breach).
5. **Add one verifier check:** a proposed test's cost must fit the scope room left after the rollout in that scope, and the budget left (dev FAIL case_121 and case_138).
6. **Candidate, needs your view: a JEV-gated second opinion.** Run JEV router on every final plan (about $0.0004 and 0.7 s per case). For flagged plans (about 30% of cases), run a second independent agent run and keep the plan the verifier and a vote prefer. Expected extra cost: about +30%.
7. **Reject:** r_sql (worse, 4x tokens), p_short, t_minimal (loop failure), x_critic (+60% cost, 2.4x time, no gain), x_blind_creative, x_claim_ledger, x_mask (no gain), ScaleDown compression (no token saving, +50% time, truncates numbers), JEV as decider (0.84 vs 1.00), cross-model vote.
8. **Undecided, please call it:** x_playbook (97.00 samples, tied on dev, built from gold examples, 2 dev FAIL), x_reversal (37/37, cheap), same-model triple vote (3x cost for about +0.5).
9. **Final run budget:** 500 cases x about $0.0055 = about $2.8 agent, about $2.4 SubQ judge for `evaluation.md`. Wall time about 1 hour at 8 workers.

## Questions for you (Phase 5)

Please make the final call. Answer each:
1. For each of my 9 choices above: agree or disagree, and why.
2. Which model and which approach for the final 500-case run?
3. What should change in the design, prompt, tools or verifier before the final run? Be concrete (file and rule).
4. Which risks do you see on the scored set (rule types the samples lack: account notes, blocks, "require at least N", test cost per arm, projected / unavailable / partial_window statuses)?
5. What else should be tested before the final run, within about 1-2 hours and a few dollars?
6. More bold or wacky ideas?
7. Which tested wacky ideas deserve a second chance, and in what changed form?

Repository: `D:\Coding\hackerrank-orchestrate-december26` (read-only for you). Key files: `code/agent/loop.py`, `code/agent/prompts.py`, `code/agent/verifier.py`, `code/docs/phase4_results.md`, `code/docs/ablation_table.md`, `code/docs/dev_table.md`, run data in `code/runs/ablation/`.


---

EXPLORATION
Don't be scared to propose bold ideas that could meaningfully benefit our work. Explore lots of options and don't be afraid of boiling the ocean. Explore freely and try crazy things. Nothing is off the table, and don't hesitate to implement wacky ideas.