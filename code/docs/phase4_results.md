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

Only muse-ember read our mp4 files natively (timestamps matched the segment table). Media cards for 77 files cost $0.038 once. Correction (Phase 6): no media file is missing. Six ads hold newline-separated image galleries; Phase 6 splits them and adds cards for the 11 gallery images (88/88 files).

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
| no_verifier | 95.44 | 36 | 0.191 | dev slice: 2 FAIL (case_138 and case_139: both judge faults, see below) |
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
- base, x_tripwire: case_121. Judge fault (Phase 6 correction): the contract defines `available_for_test_usd` as the budget left after rollout, so the test does not need scope-cap room. The plan is correct on this point.
- hybrid, x_playbook: case_189. The latest audit of ad_140 is pending and the request says "defer that ad and use the settled alternative" (ad_139). Both funded ad_140. x_playbook has no seed, so this is not evidence about the seed. n=1.
- x_playbook, no_verifier: case_138. Judge fault, same reason as case_121 (test cost is paid from the post-rollout balance, not from scope room).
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
