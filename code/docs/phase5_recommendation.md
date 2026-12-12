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
