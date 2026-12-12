1. Parse the request first: objective, outcome definition, secondary metric with operator and limit, budget, as-of cutoff, decision deadline, eligible geos/audiences/placements, and every signed cap. Allocate only among bookable options.

2. Apply the outcome definition literally. Count only attributed, eligible, paid, fulfilled, verified, delivered, attended, received, retained, or receipt-confirmed events as specified. Deduplicate by customer, household, order, project, organization, or campaign code when required. Deduct cancellations, returns, rejects, and uninstalls where the definition says so.

3. Separate the reported metric from the billing outcome. If activity is counted per line but credit is per household, report household credit only when all required lines are active and transfers complete inside the stated window.

4. For cost-per-outcome, rank qualifying options by cost per credited outcome. For maximum confirmed outcomes, rank by confirmed volume within caps. For net value, use net contribution after returns at the stated unit value and keep inside stock limits.

5. Apply the secondary operator exactly. Equality satisfies both “at most” and “at least” limits. If a reviewer treats a result exactly at a floor as a rejection, correct the interpretation. Compute the pass/fail rate from the reviewed cohort only.

6. Exclude any ad that fails the secondary limit, even if it is cheaper, has higher volume, or looks stronger historically. If an apparent winner later loses customers through cancellations, returns, uninstalls, or no-shows, compare it with the ad you would actually buy.

7. Do not book on a pending report. A report not visible at the cutoff cannot change today’s allocation. If it lands before the deadline, name the candidate that could be revisited and what it must clear. If it lands after the deadline, exclude it and say why.

8. Commit only dollars backed now. If a pending candidate is cheaper but unfinished, fund the backed option, leave the remainder unallocated, and explain whether the pending candidate would be worth revisiting if its rate cleared.

9. Enforce eligibility before performance. Archives, historical deliveries, out-of-scope geos, ineligible audiences, closed intake, and exhausted slots cannot receive money even with strong history. Check current bookability.

10. Enforce every cap: signed ad limits, booking caps, stock limits, market caps, and zero-spend stops. A zero cap is a hard stop. Allocate up to the cap; leave budget unallocated when the cap binds. If a market is capped out, say so and do not invent room.

11. Treat ad limits as per ad and per scope. The same variant may receive separate allocations in separate scopes when each scope is eligible and has room. Do not merge caps across scopes.

12. Fill `allocations_json` with one object per funded ad/scope: `ad_variant_id`, `scope` containing `scope_id`, and `allocation_usd`. Sum allocations must not exceed the budget. If nothing qualifies, use an empty array.

13. Fill `unallocated_budget_usd` as budget minus committed allocations. It may be the full budget. Do not force-spend it.

14. Fill `comparisons_json` only with real completed comparisons or proposed tests. For analyzed comparisons, include status, comparison id, arms, the one varied element, held-fixed elements, and a finding with cost per outcome and the secondary result against its limit.

15. For proposed tests, use status “proposed,” a null comparison id, arms, the single varied element, held-fixed elements, and a decision rule: switch only if primary cost improves and the secondary limit still passes after both arms settle; keep the control if unclear.

16. Hold fixed everything that is not being tested: audience, price, offer, placement, CTA, copy except the tested line, dates, and media budget per arm. Randomize arms.

17. For a single opening-shot test, propose one test, vary only the opening scene, hold the rest fixed, and include a timestamp or segment reference for the opening shot. Measure completed credited outcomes, not clicks.

18. Cost the test before running it. State estimated cost, available balance after committed rollout, and whether it fits. If each arm cannot meet its minimum, defer the test and show the shortfall. If it fits, show per-arm affordability.

19. Fill `creative_recommendations_json` with `ad_variant_id`, `element`, `reference`, `proposed_change`, `reason`, and `source_id`. Cite the actual live ad, copy line, or video segment. Recommend only approved, offerable changes tied to the credited outcome.

20. Do not borrow a peer’s performance as a benchmark when the peer creative bundles several incentives or ran in a separate flight. Identify the bundled angle, explain why the comparison is unfair, and test the angle with the client’s own audience, price, and offer held fixed.

21. Match creative to placement. Location-specific or venue-specific copy cannot travel to a different named location. Generic copy may travel only if approved and the destination has no hard stop.

22. When pricing markets independently, do not reuse one market’s cost. Select the variant per market, then report the actual copy and cost per eligible outcome for each selected message.

23. When asked for a cushion or gap, compute limit minus observed rate, or observed minus floor, in percentage points from the reviewed cohort. State whether the result passes the operator.

24. When a report is pending but a candidate would be cheaper, explain the trade-off: current backed buy versus possible revisit if the pending rate clears. Do not reserve money against an unverified report.

25. If the budget is signed to a cap before an experiment, fully book to the cap with the qualifying ad first. Then evaluate whether any test remains affordable.

26. Fill `rationale` concisely: chosen ads/scopes, excluded alternatives, cap effects, secondary pass/fail, pending-report treatment, and test deferral or approval. Do not add hidden arithmetic.

27. Keep all outputs internally consistent: every allocation appears in rationale; every excluded ad has a reason; every test has arms, cost, fit, and decision rule; every creative recommendation has a source.

28. When no option qualifies, return empty allocations and comparisons as appropriate, leave the full budget unallocated, and state the blocking limit, cap, deadline, or eligibility issue.