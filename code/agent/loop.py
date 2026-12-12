"""Tool-calling agent loop. The model decides which tools to call and how to decide.

Deterministic code here only executes tools, runs the verifier and records traces.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path

from . import prompts
from .calc import Calculator
from .data import CaseEnv, dumps
from .llm import ChatClient, scaledown_compress
from .media import CreativeInspector
from .verifier import verify


@dataclass
class Config:
    name: str = "baseline"
    provider: str = "deepseek"
    reasoning_effort: str | None = None
    prompt: str = "full"            # full | short
    retrieval: str = "tools"        # tools | pack | sql
    toolset: str = "full"           # full | minimal
    media: bool = True
    verifier: bool = True
    max_revisions: int = 2
    hide_future: bool = True
    calc: bool = True
    approach: str = "agentic"       # agentic | hybrid
    extras: list = field(default_factory=list)  # claim_ledger, blind_creative, reversal, playbook, tripwire, critic
    max_turns: int = 40
    critic_provider: str = "subq"


def _fn(name, desc, props, required=()):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": list(required)}}}


_IDS = {"type": "array", "items": {"type": "string"}}
_ARR = {"type": "array", "items": {"type": "object"}}
PLAN_PROPS = {
    "allocations": _ARR, "unallocated_budget_usd": {"type": "number"}, "decision_metrics": _ARR,
    "creative_recommendations": _ARR, "comparisons": _ARR, "evidence_refs": _ARR, "rationale": {"type": "string"},
}
PLAN_REQ = list(PLAN_PROPS)

TOOL_DEFS = {
    "get_case": _fn("get_case", "The request row: question, as_of cutoff, decision_deadline, budget, objective, success_event, secondary metric, operator and limit.", {}),
    "get_brief": _fn("get_brief", "The campaign brief (goal, audience, qualifying outcome, budget, testing allowance).", {}),
    "list_scopes": _fn("list_scopes", "All scopes of this case with eligibility, spend caps, audience dimensions and the deliveries in each.", {}),
    "query_performance": _fn("query_performance", "Deliveries in this case's scopes with outcome and secondary reports visible at as_of, plus derived spend per outcome and secondary rate. Filter by scope_ids and/or ad_ids.", {"scope_ids": _IDS, "ad_ids": _IDS}),
    "get_delivery": _fn("get_delivery", "Any delivery by ID (including peer or other-scope deliveries named in the request) with its reports.", {"delivery_ids": _IDS}, ["delivery_ids"]),
    "get_peer_ads": _fn("get_peer_ads", "Peer (competitor) ads linked to this campaign, with copy and deliveries.", {}),
    "get_limits": _fn("get_limits", "Ad-specific spend or capacity limits for this case's scopes, every visible version with its reason text and effective dates.", {"scope_ids": _IDS, "ad_ids": _IDS}),
    "get_ab_tests": _fn("get_ab_tests", "Completed A/B comparisons that involve this case's deliveries: arms, assignment, changed element, held-fixed text and per-arm delivery reports.", {}),
    "get_video_segments": _fn("get_video_segments", "Video segment engagement: segment windows, playbacks at start and end, CTA clicks, CTA clicks per 100 start playbacks.", {"delivery_ids": _IDS, "ad_ids": _IDS}),
    "inspect_creative": _fn("inspect_creative", "Ad copy, CTA and a description of the image or video (scenes with timestamps, on-screen text, audio). Optional question is sent to a vision model with the actual media.", {"ad_ids": _IDS, "question": {"type": "string"}}, ["ad_ids"]),
    "calc": _fn("calc", "Exact arithmetic. Pass several labelled expressions at once. Supports + - * / // % ** floor ceil round min max sum abs.", {"expressions": {"type": "array", "items": {"type": "object", "properties": {"label": {"type": "string"}, "expression": {"type": "string"}}, "required": ["expression"]}}}, ["expressions"]),
    "check_plan": _fn("check_plan", "Dry-run the verifier on a draft plan (same arguments as submit_plan). Returns errors and warnings.", PLAN_PROPS, PLAN_REQ),
    "submit_plan": _fn("submit_plan", "Submit the final plan. The verifier runs; fix any errors it returns and submit again.", PLAN_PROPS, PLAN_REQ),
    "run_sql": _fn("run_sql", "Read-only SQL over cutoff-filtered views: scopes, deliveries, outcomes, secondary, limits, ads, ab_tests, segments. Rows after as_of are already removed. Returns at most 200 rows.", {"sql": {"type": "string"}}, ["sql"]),
    "get_playbook": _fn("get_playbook", "Short notes about this kind of request, written from earlier solved cases.", {}),
}

FULL = ["get_case", "get_brief", "list_scopes", "query_performance", "get_delivery", "get_peer_ads", "get_limits",
        "get_ab_tests", "get_video_segments", "inspect_creative", "calc", "check_plan", "submit_plan"]
MINIMAL = ["list_scopes", "query_performance", "get_limits", "calc", "submit_plan"]


def tool_list(cfg: Config) -> list[str]:
    names = list(FULL if cfg.toolset == "full" else MINIMAL)
    if cfg.retrieval == "pack":
        names = [n for n in names if n in ("calc", "check_plan", "submit_plan", "inspect_creative", "get_delivery")]
    if cfg.retrieval == "sql":
        names = ["run_sql", "inspect_creative", "calc", "check_plan", "submit_plan"]
    if not cfg.media:
        names = [n for n in names if n not in ("inspect_creative",)]
    if not cfg.calc:
        names = [n for n in names if n != "calc"]
    if not cfg.verifier:
        names = [n for n in names if n != "check_plan"]
    if "playbook" in cfg.extras:
        names.insert(0, "get_playbook")
    return names


def evidence_pack(env: CaseEnv) -> str:
    parts = {"case": env.get_case(), "brief": env.get_brief()["brief"], "scopes": env.list_scopes(),
             "performance": env.query_performance(), "limits": env.get_limits(), "ab_tests": env.get_ab_tests(),
             "video_segments": env.get_video_segments(), "peer_ads": env.get_peer_ads()}
    # Client creatives: copy, CTA and the cached media card (no live vision call).
    cid = env.case["campaign_id"]
    ids = [a["ad_id"] for a in env.t["ads"] if a["campaign_id"] == cid and a["ad_source"] == "campaign"]
    parts["client_creatives"] = CreativeInspector(enabled=True)(env, ids)["creatives"]
    return dumps(parts)


def _numbers(text: str) -> set[str]:
    return {n.rstrip(".") for n in re.findall(r"\d+(?:\.\d+)?", text or "")}


class Agent:
    def __init__(self, case: dict, cfg: Config, ledger=None, out_dir: Path | None = None, playbooks: dict | None = None, seed_plan: dict | None = None):
        self.case = case
        self.cfg = cfg
        self.env = CaseEnv(case, hide_future=cfg.hide_future)
        self.calc = Calculator()
        self.client = ChatClient(cfg.provider, ledger=ledger, case_id=case["case_id"], tag="agent", reasoning_effort=cfg.reasoning_effort)
        self.ledger = ledger
        self.inspector = CreativeInspector(ledger=ledger, case_id=case["case_id"], enabled=cfg.media)
        self.out_dir = out_dir
        self.playbooks = playbooks or {}
        self.seed_plan = seed_plan
        self.trace: list[dict] = []
        self.revisions = 0
        self.warned = False
        self.final_plan = None  # set only when a plan passes the verifier
        self.draft_plan = None  # latest submitted plan
        self.accepted = False
        self.gave_up = False
        self.call_seen: dict[str, int] = {}
        self.verdict = None
        self.tool_counts: dict[str, int] = {}
        self.critic_done = False
        self.tripwire_done = False
        self.mask = {}
        if "mask" in cfg.extras:  # identity masking: rename ad and scope IDs the model sees
            ids = sorted({s["scope_id"] for s in self.env.scopes} | {d["ad_id"] for s in self.env.scopes for d in self.env.idx["del_by_scope"].get(s["scope_id"], [])},
                         key=lambda x: (x.split("_")[0], int(x.split("_")[1])))
            import random as _r
            rng = _r.Random(case["case_id"])
            nums = rng.sample(range(900, 9999), len(ids))
            self.mask = {i: f"{i.split('_')[0]}_{n}" for i, n in zip(ids, nums)}
            self.unmask_map = {v: k for k, v in self.mask.items()}

    def _sub(self, text: str, m: dict) -> str:
        if not m:
            return text
        return re.sub(r"\b(?:ad|scope)_\d+\b", lambda x: m.get(x.group(0), x.group(0)), text)

    # ---- tool execution ----
    def run_tool(self, name: str, args: dict):
        res = self._run_tool(name, args)
        if name not in ("submit_plan", "check_plan"):
            key = name + json.dumps(args, sort_keys=True)
            self.call_seen[key] = self.call_seen.get(key, 0) + 1
            if self.call_seen[key] >= 3 and isinstance(res, dict):
                res = {"note": "You already made this exact call. Use the earlier result and move on.", **res}
        return res

    def _run_tool(self, name: str, args: dict):
        e = self.env
        self.tool_counts[name] = self.tool_counts.get(name, 0) + 1
        if name == "get_case":
            return e.get_case()
        if name == "get_brief":
            return e.get_brief()
        if name == "list_scopes":
            return e.list_scopes()
        if name == "query_performance":
            return e.query_performance(args.get("scope_ids"), args.get("ad_ids"))
        if name == "get_delivery":
            return e.get_delivery(args.get("delivery_ids") or [])
        if name == "get_peer_ads":
            return e.get_peer_ads()
        if name == "get_limits":
            return e.get_limits(args.get("scope_ids"), args.get("ad_ids"))
        if name == "get_ab_tests":
            return e.get_ab_tests()
        if name == "get_video_segments":
            return e.get_video_segments(args.get("delivery_ids"), args.get("ad_ids"))
        if name == "inspect_creative":
            return self.inspector(e, args.get("ad_ids") or [], args.get("question"))
        if name == "calc":
            return self.calc(expressions=args.get("expressions"), expression=args.get("expression"))
        if name == "run_sql":
            from .sqltool import run_sql
            return run_sql(e, args.get("sql", ""))
        if name == "get_playbook":
            return {"playbook": self.playbooks.get("text", "No playbook available.")}
        if name == "check_plan":
            res = verify(args, e)
            res.update(self._extra_checks(args))
            return res
        if name == "submit_plan":
            return self._submit(args)
        return {"error": f"unknown tool {name}"}

    def _extra_checks(self, plan: dict) -> dict:
        out = {}
        if "claim_ledger" in self.cfg.extras:
            allowed = {str(c["value"]) for c in self.calc.claims.values()}
            allowed |= {str(round(float(c["value"]), 2)) for c in self.calc.claims.values() if isinstance(c["value"], (int, float))}
            text = " ".join([plan.get("rationale", "")] + [str(c.get("finding", "")) for c in plan.get("comparisons", []) if isinstance(c, dict)])
            raw = json.dumps(self.trace)
            orphan = sorted(n for n in _numbers(text) if n not in allowed and n not in raw and len(n) > 1)
            if orphan:
                out["claim_ledger_orphans"] = orphan[:15]
        return out

    def _accept(self, plan: dict):
        self.final_plan = plan
        self.accepted = True
        return {"accepted": True}

    def _submit(self, plan: dict):
        self.draft_plan = plan
        if not self.cfg.verifier:
            self.verdict = {"ok": True, "skipped": True}
            return self._accept(plan)
        res = verify(plan, self.env)
        res.update(self._extra_checks(plan))
        self.verdict = res
        if res["errors"]:  # hard errors are never accepted
            self.revisions += 1
            if self.revisions > self.cfg.max_revisions + 2:
                self.gave_up = True
                return {"accepted": False, "errors": res["errors"], "instruction": "Too many failed submissions; stopping."}
            return {"accepted": False, "errors": res["errors"], "warnings": res["warnings"],
                    "instruction": "Fix every error and submit_plan again."}
        if res["warnings"] and not self.warned and self.revisions < self.cfg.max_revisions:
            self.warned = True
            self.revisions += 1
            return {"accepted": False, "warnings": res["warnings"],
                    "instruction": "Fix each warning or keep the plan if you are sure (e.g. the request authorises it); then call submit_plan again. Keep your justification in the rationale."}
        if "tripwire" in self.cfg.extras and not self.tripwire_done:
            self.tripwire_done = True
            from baselines.greedy import solve
            g = solve(self.case)
            mine = sorted((a.get("ad_variant_id"), (a.get("scope") or {}).get("scope_id"), a.get("allocation_usd")) for a in plan.get("allocations", []))
            theirs = sorted((a["ad_variant_id"], a["scope"]["scope_id"], a["allocation_usd"]) for a in g["allocations"])
            if mine != theirs:
                return {"accepted": False, "tripwire": f"A simple rule-based screen proposes allocations {theirs}. Yours are {mine}. Re-check the evidence: if you are right, resubmit unchanged with your reason in the rationale; otherwise revise."}
        if "critic" in self.cfg.extras and not self.critic_done:
            self.critic_done = True
            crit = self._critic(plan)
            if crit and "NO_ISSUE" not in crit:
                return {"accepted": False, "critic": crit[:3000], "instruction": "An independent reviewer raised this. Check it against the evidence; revise or resubmit unchanged with a reason."}
        return self._accept(plan)

    def _critic(self, plan: dict) -> str | None:
        client = ChatClient(self.cfg.critic_provider, ledger=self.ledger, case_id=self.case["case_id"], tag="critic", reasoning_effort="low")
        pack = evidence_pack(self.env)
        msg = [{"role": "system", "content": "You are a skeptical agency CFO. Find the single most important error in the proposed plan: a violated cap, eligibility rule, secondary limit, cutoff, wrong record or wrong arithmetic, or a missed request instruction. Quote the record IDs. If there is no real error, reply NO_ISSUE."},
               {"role": "user", "content": f"Request and evidence:\n{pack[:60000]}\n\nProposed plan:\n{dumps(plan)}"}]
        try:
            j = client.chat(msg, max_tokens=6000)
            return j["choices"][0]["message"].get("content") or ""
        except Exception:  # noqa: BLE001
            return None

    # ---- main loop ----
    def run(self) -> dict:
        cfg = self.cfg
        names = tool_list(cfg)
        tools = [TOOL_DEFS[n] for n in names]
        extras_txt = [getattr(prompts, x.upper()) for x in cfg.extras if hasattr(prompts, x.upper())]
        sys = prompts.system_prompt(cfg.prompt, extras_txt)
        req = {k: v for k, v in self.case.items()}
        user = "Client request (case row):\n" + dumps(req)
        if cfg.retrieval == "pack":
            user += "\n\nAll case evidence visible at as_of:\n" + evidence_pack(self.env)
        if self.seed_plan is not None:
            user += "\n\nA rule-based draft plan is below. It may be wrong: verify it with the tools, fix it, and complete every field before you submit.\n" + dumps(self.seed_plan)
        messages = [{"role": "system", "content": sys}, {"role": "user", "content": self._sub(user, self.mask)}]
        t0 = time.time()
        nudges = 0
        for turn in range(cfg.max_turns):
            try:
                j = self.client.chat(messages, tools=tools, max_tokens=16000)
            except RuntimeError as e:
                self.trace.append({"error": str(e)})
                break
            msg = j["choices"][0]["message"]
            am = {"role": "assistant", "content": msg.get("content") or ""}
            if msg.get("reasoning_content"):
                am["reasoning_content"] = msg["reasoning_content"]
            calls = msg.get("tool_calls") or []
            if calls:
                am["tool_calls"] = calls
            messages.append(am)
            self.trace.append({"turn": turn, "content": am["content"], "tool_calls": [{"name": c["function"]["name"], "arguments": c["function"]["arguments"]} for c in calls]})
            if not calls:
                nudges += 1
                if nudges > 3:
                    break
                messages.append({"role": "user", "content": "Continue with tool calls. When the plan is ready, call submit_plan with all fields."})
                continue
            done = False
            for c in calls:
                name = c["function"]["name"]
                try:
                    raw_args = c["function"]["arguments"] or "{}"
                    if self.mask:
                        raw_args = self._sub(raw_args, self.unmask_map)
                    args = json.loads(raw_args)
                    if not isinstance(args, dict):
                        raise ValueError("arguments must be an object")
                    if name not in names:
                        res = {"error": f"tool {name} is not available"}
                    else:
                        res = self.run_tool(name, args)
                except Exception as ex:  # noqa: BLE001 - report tool errors to the model
                    res = {"error": f"{type(ex).__name__}: {ex}"[:500]}
                out = self._sub(dumps(res), self.mask)
                if "compress" in cfg.extras and len(out) > 2000 and name not in ("check_plan", "submit_plan", "calc"):
                    try:  # ScaleDown CDM compress (ablation only)
                        out = scaledown_compress(out, self.case["question"], ledger=self.ledger, case_id=self.case["case_id"], rate=0.6)
                    except Exception:  # noqa: BLE001 - keep the raw output if compression fails
                        pass
                messages.append({"role": "tool", "tool_call_id": c["id"], "content": out})
                self.trace.append({"tool": name, "result": out})
                if name == "submit_plan" and (self.accepted or self.gave_up):
                    done = True
            if done:
                break
        elapsed = time.time() - t0
        result = {"case_id": self.case["case_id"], "config": asdict(cfg), "plan": self.final_plan or self.draft_plan, "accepted": self.accepted, "verdict": self.verdict,
                  "revisions": self.revisions, "turns": len([t for t in self.trace if "turn" in t]), "elapsed_s": round(elapsed, 1),
                  "tool_counts": self.tool_counts, "retrieved": sorted(self.env.retrieved), "calc_claims": self.calc.claims}
        if self.out_dir:
            self.out_dir.mkdir(parents=True, exist_ok=True)
            (self.out_dir / f"{self.case['case_id']}.json").write_text(dumps({**result, "trace": self.trace}), encoding="utf-8")
        return result
