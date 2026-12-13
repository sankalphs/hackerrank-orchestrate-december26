"""Reference-free evaluator for scored cases: deterministic checks + an LLM judge.

Checks per case:
- Evidence: brief/scopes/performance retrieved; every cited ID exists and is visible at as_of; cited IDs were retrieved.
- Reasoning: verifier metric recompute warnings; comparison cost arithmetic; creative references cite a source.
- Decision: budget, eligibility, caps, secondary limit (verifier errors and warnings).
- LLM judge (a different model from the agent) reads the evidence pack and the plan and returns a verdict.
"""
from __future__ import annotations

import json

from agent.data import CaseEnv, dumps
from agent.llm import ChatClient
from agent.loop import evidence_pack
from agent.verifier import verify

JUDGE_SYS = """You audit a media plan written by an AI agent for one client request. You get the request, all evidence visible at the cutoff, the agent's plan and an automatic verifier report.
Check three things and be strict:
1. Evidence: did the plan use the right scope, records and cutoff? Did it ignore relevant records (signed vs provisional limits, superseding outcome reports, pending reports, A/B tests, ineligible scopes)?
2. Reasoning: are the metrics computed from the right records (qualifying outcome rows, not funnel rows)? Do creative claims follow from the evidence? Does any proposed test answer the client's question (with cost and timing only under the test-cost rule below)? Did it answer every explicit question in the request?
3. Decision: does the allocation follow the objective and respect eligibility, budget, caps and the secondary limit?
Return JSON only: {"evidence": 0-2, "reasoning": 0-2, "decision": 0-2, "verdict": "PASS"|"REVIEW"|"FAIL", "issues": ["short issue with record IDs", ...]}.
PASS = no material issue. REVIEW = minor issues or unanswered sub-question. FAIL = wrong allocation, limit breach, wrong records or invented numbers.
A wrong allocation is FAIL, not REVIEW: the plan funds an ad other than the one its own ranking or rationale names as best, or funds an eligible ad that the evidence shows is worse on the primary metric than another eligible ad that meets the secondary limit, when no stated rule (eligibility, secondary limit, budget or scope cap, minimum volume) excludes the better ad.
Output contract rules (a plan that follows them is correct; do not flag them):
- available_for_test_usd is the budget left after the rollout. A proposed test is paid from that balance; it does not need room under a scope cap.
- Past delivery spend is evidence. It does not use up a scope cap or an ad limit unless the limit text says so; caps govern the new booking.
- Test cost rule. The problem statement says: "When the request gives test prices, add the cost of both arms and any one-time fees. Compare that estimate to the budget left after the rollout you recommend. If the request gives a date for using the result, include the time needed for both delivery and reporting." and "The proposed test is a plan for the client to consider later."
  So ask for estimated_cost_usd, available_for_test_usd, fits_budget or any test funding only when the request gives a test price or fee (per arm, per slot, a setup fee), or names a record that states one (for example signed slot quotes). Ask for fits_deadline or test timing only when the request gives a date for using the test result.
  The campaign budget, a brief's testing allowance and the decision or booking deadline are not test prices and not result dates. A proposed test with no money left after the rollout is valid. When the rule does not apply, do not flag missing cost, funding or timing; quote the request sentence that creates the duty when you do flag it.
- Status words: confirmed = settled by the cutoff; pending = still expected; unavailable = no usable value (missing report, zero denominator); partial_window = part of the window; projected = forecast. A pending or unavailable secondary gives meets_limit null and no funding today.
- Default allocation when the request adds no rule: in each eligible scope, fund the best ad that passes the secondary limit up to min(scope cap, ad limit, remaining budget); leave the rest unallocated.
- Element credit only when a comparison isolates the element. Peer ads are benchmarks only when comparable."""


def metric_record_checks(plan: dict, env: CaseEnv) -> list[str]:
    """Each observed decision_metrics row must use a visible delivery spend and outcome count (single or pooled)."""
    import itertools
    out = []
    idx, ev = env.idx, env.case["success_event"]
    for m in plan.get("decision_metrics") or []:
        if not isinstance(m, dict) or not isinstance(m.get("scope"), dict) or (m.get("primary") or {}).get("status") == "projected":
            continue
        ad, sid = m.get("ad_variant_id"), m["scope"].get("scope_id")
        dels = [d for d in idx["del_by_scope"].get(sid, []) if d["ad_id"] == ad and d["delivery_date"] <= env.as_of]
        if not dels:
            continue
        sp = m.get("spend_usd")
        spends = [d["spend_usd"] for d in dels] + [sum(d["spend_usd"] for d in dels)]
        if isinstance(sp, (int, float)) and not any(abs(sp - x) <= 0.011 for x in spends):
            out.append(f"{ad}/{sid}: spend_usd {sp} matches no visible delivery spend {sorted(set(round(x, 2) for x in spends))}")
        q = m.get("qualifying_outcomes")
        if isinstance(q, (int, float)) and q != 0:
            per = [[o["count"] for o in idx["out_by_del"].get(d["delivery_id"], []) if o["event"] == ev and o["stage"] == "outcome"
                    and env.visible(o["reported_on"]) and o["count"] is not None] or [0] for d in dels]
            counts = {sum(c) for c in itertools.product(*per)} | {x for r in per for x in r}
            if q not in counts:
                out.append(f"{ad}/{sid}: qualifying_outcomes {q} matches no visible outcome count {sorted(counts)[:6]}")
    return out


def deterministic_checks(plan: dict | None, env: CaseEnv, retrieved: set | None) -> dict:
    if not plan:
        return {"ok": False, "errors": ["no plan"], "warnings": []}
    v = verify(plan, env)
    notes = metric_record_checks(plan, env)
    if retrieved is not None:
        cited = {e.get("source_id") for e in plan.get("evidence_refs") or [] if isinstance(e, dict)}
        unretrieved = sorted(c for c in cited if c and c not in retrieved and not c.startswith(("case_", "campaign_", "arm_")))
        if unretrieved:
            notes.append(f"cited but never retrieved by a tool: {unretrieved[:8]}")
        need = {s["scope_id"] for s in env.scopes}
        if not (need & retrieved):
            notes.append("no case scope was retrieved")
    return {"ok": v["ok"], "errors": v["errors"], "warnings": v["warnings"] + notes}


def judge_pack(env: CaseEnv) -> str:
    """The agent-side evidence pack plus what the agent can also reach with its tools:
    peer creative cards and video segments of the case ads in any scope (visible at as_of)."""
    from agent.media import CreativeInspector
    base = evidence_pack(env)
    cid = env.case["campaign_id"]
    peers = [a["ad_id"] for a in env.t["ads"] if a["campaign_id"] == cid and a["ad_source"] == "peer"]
    ads = sorted({d["ad_id"] for d in env.query_performance()["deliveries"]})
    extra = {"peer_creatives": CreativeInspector(enabled=True)(env, peers)["creatives"],
             "video_segments_of_case_ads_all_scopes": env.get_video_segments(ad_ids=ads) if ads else {}}
    return base + "\n" + dumps(extra)


def live_media_answers(trace: list | None) -> list[dict]:
    """Live inspect_creative answers the agent received (vision-model answers to its own questions), read from the agent trace."""
    pending, out = [], []
    for s in trace or []:
        for c in s.get("tool_calls") or []:
            if c.get("name") == "inspect_creative":
                pending.append(c.get("arguments"))
        if s.get("tool") == "inspect_creative":
            args = pending.pop(0) if pending else None
            try:
                q = json.loads(args).get("question") if args else None
                res = json.loads(s.get("result") or "{}")
            except (ValueError, AttributeError):
                continue
            for cr in res.get("creatives") or []:
                if cr.get("answer"):
                    out.append({"ad_id": cr.get("ad_id"), "question": q, "answer": cr["answer"]})
    return out


def llm_judge(case: dict, plan: dict | None, checks: dict, provider: str = "subq", ledger=None, live_media: list | None = None) -> dict:
    if not plan:
        return {"verdict": "FAIL", "issues": ["no plan"], "evidence": 0, "reasoning": 0, "decision": 0}
    env = CaseEnv(case)
    client = ChatClient(provider, ledger=ledger, case_id=case["case_id"], tag="judge", reasoning_effort="low")
    live = ("\n\nLive creative inspection answers the agent received (a vision model's answers to the agent's questions; "
            f"model answers, not records):\n{dumps(live_media)[:20000]}") if live_media else ""
    msg = [{"role": "system", "content": JUDGE_SYS},
           {"role": "user", "content": f"Evidence pack:\n{judge_pack(env)[:100000]}{live}\n\nAgent plan:\n{dumps(plan)}\n\nVerifier report:\n{dumps(checks)}"}]
    err = None
    for max_tokens in (6000, 12000, 16000):  # empty content usually means reasoning used the token budget
        try:
            j = client.chat(msg, max_tokens=max_tokens)
            txt = j["choices"][0]["message"].get("content") or ""
            out = json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
            if out.get("verdict") not in ("PASS", "REVIEW", "FAIL"):
                out["verdict"] = "REVIEW"
            return out
        except Exception as e:  # noqa: BLE001
            err = e
    return {"verdict": "REVIEW", "issues": [f"judge error: {str(err)[:120]}"]}


def final_verdict(checks: dict, judge: dict) -> str:
    if checks["errors"]:
        return "FAIL"
    if judge.get("verdict") == "FAIL":
        return "FAIL"
    if judge.get("verdict") == "REVIEW" or checks["warnings"]:
        return "REVIEW"
    return "PASS"
