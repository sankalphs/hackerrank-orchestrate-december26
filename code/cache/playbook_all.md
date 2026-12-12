1. Parse the request into a decision contract: objective, primary outcome definition, secondary metric with operator and limit, cutoff, deadline, budget, eligible markets/scopes, ad/market/stock caps, and any special counting rule. Treat the secondary limit as a hard eligibility gate, not a tiebreaker.

2. Count only outcomes matching the stated definition. Apply required state transitions (paid, fulfilled, kept through the return window, delivered, verified, attended, confirmed) and entity rules (first per new customer after an attributed install, all required lines active, first workflow, first published project, dedupe IDs). Never count clicks, starts, installs, bookings, scans, or requests as outcomes unless the request says so.

3. Evaluate secondary metrics from the reviewed cohort with the stated operator. For `<=` limits (failure, rejection, return, no-show, uninstall, substitution, cancellation), equality passes. For `>=` floors (success or verification), equality also passes. A reviewer treating an exact-floor value as a rejection is wrong.

4. Exclude any ad/scope that fails the secondary gate, is ineligible, out of scope, closed, archived, or capped at zero. Historical volume or cheap cost cannot override ineligibility. A city label is not eligibility; trace copied requests to their delivery and verify the audience/scope can be booked.

5. Respect every cap at its own level: ad cap, market/state cap, stock cap, and remaining budget. Allocate `min(available budget, binding cap, supported spend)`. If caps bind, leave the balance unallocated and state where it sits. If an ad cap is exhausted, another eligible ad may use remaining market room; if the market cap is exhausted, stop.

6. For cost-per-outcome, rank eligible passing placements by cost per counted outcome, cheapest first, within each market’s cap. If the same creative is approved in multiple markets, price each market independently and emit separate allocations for each funded scope.

7. For net value, use the stated retained-order value and rank by net contribution per dollar of observed spend; report both total net and per-dollar efficiency. For max-confirmed-outcomes, still enforce the secondary gate, then favor the placement that can produce the most confirmed outcomes within caps.

8. Use pending reports only as future context. If a report is not visible at cutoff or arrives after the deadline, it cannot approve today’s booking. Book the best supported option now, say whether the pending variant would be worth revisiting if it cleared, and do not reserve spend for it.

9. When a pending variant looks cheaper, compare it on cost per outcome conditional on passing the limit, but keep today’s allocation on settled evidence. If nothing is bookable, allocate nothing and return the full budget as unallocated.

10. For stress tests, add an adverse event to the same reviewed cohort with the denominator held fixed, recompute the rate, and compare to the limit. Report whether it still passes and the cushion in percentage points; if it fails, say approval would be lost.

11. For “maximum failures tolerated,” solve from the reviewed cohort size and limit, then check candidates against that integer tolerance. For percentage-point gaps, compute the leader’s rate minus the required floor or ceiling in points, even if the leader is ineligible.

12. Pool combined rates only by summing numerators and denominators across booked cohorts; never average percentages. Sum outcome counts across booked ads when the request asks for a combined historical total.

13. Normalize when asked: outcomes per unit of observed spend, delivered share of starts, cost per eligible estimate, cost per verified workflow, and similar ratios. Use observed spend and counted outcomes, not modeled or raw interest signals.

14. If the request asks for a test, add a proposed comparison with paired arms, vary a single element, and hold fixed audience, placement, copy/creative, CTA, offer, dates, and spend. State a decision rule tied to the primary cost and the secondary limit. Use an analyzed comparison only for what it actually varied; if it changed multiple things, do not attribute the lift to one.

15. Cost a test from the per-arm minimum times the number of arms. Compute available test money as budget minus committed allocation, set `fits_budget` accordingly, and give the shortfall if it does not fit. If the balance is insufficient, defer the test while still documenting the proposed design.

16. Creative recommendations are optional and only when creative/test guidance is requested. Use `ad_variant_id`, `element`, `reference` (timestamp or segment for video), `proposed_change`, `reason`, and `source_id`. Recommend a single concrete edit, preserve other elements, and base it on observed segment performance; if the claim is confounded, propose an isolating test.

17. Fill `allocations_json` as objects with `ad_variant_id`, `scope.scope_id`, and `allocation_usd`. Fill `unallocated_budget_usd` with the uncommitted balance. Fill `comparisons_json` with analyzed or proposed entries using the required fields. Fill `creative_recommendations_json` as an array, empty when none are warranted.

18. Write the rationale tightly: chosen ad/scope, why alternatives were excluded (secondary failure, pending, ineligible, cap, closed), how much is unallocated and why, and any revisit/test recommendation. Keep it consistent with the numeric allocations and never cite unsupported evidence.