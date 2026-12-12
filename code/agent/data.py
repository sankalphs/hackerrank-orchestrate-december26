"""Deterministic data tools over the challenge SQLite files.

The tools only retrieve, filter by the `as_of` cutoff and do arithmetic.
They never choose an ad, a row version or an allocation for the agent.
"""
from __future__ import annotations

import csv
import json
import sqlite3
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "dataset"


def _rows(db: str, sql: str, args=()):
    con = sqlite3.connect(DATASET / f"{db}.sqlite")
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, args)]
    finally:
        con.close()


@lru_cache(maxsize=None)
def tables():
    """Load every table once. The files are small (a few thousand rows)."""
    t = {
        "scopes": _rows("case_scopes", "select * from case_scopes"),
        "deliveries": _rows("delivery_report", "select * from delivery_report"),
        "outcomes": _rows("outcome_reports", "select * from outcome_reports"),
        "secondary": _rows("secondary_reports", "select * from secondary_reports"),
        "limits": _rows("ad_limits", "select * from ad_limits"),
        "ads": _rows("ads", "select * from ads"),
        "ab": _rows("ab_tests", "select * from ab_tests"),
        "segments": _rows("video_segment_metrics", "select * from video_segment_metrics"),
    }
    idx = {
        "scope": {s["scope_id"]: s for s in t["scopes"]},
        "delivery": {d["delivery_id"]: d for d in t["deliveries"]},
        "ad": {a["ad_id"]: a for a in t["ads"]},
        "out_by_del": {},
        "sec_by_del": {},
        "seg_by_del": {},
        "del_by_scope": {},
        "ab_by_cmp": {},
        "ab_by_del": {},
    }
    for o in t["outcomes"]:
        idx["out_by_del"].setdefault(o["delivery_id"], []).append(o)
    for o in t["secondary"]:
        idx["sec_by_del"].setdefault(o["delivery_id"], []).append(o)
    for o in t["segments"]:
        idx["seg_by_del"].setdefault(o["delivery_id"], []).append(o)
    for d in t["deliveries"]:
        idx["del_by_scope"].setdefault(d["scope_id"], []).append(d)
    for a in t["ab"]:
        idx["ab_by_cmp"].setdefault(a["comparison_id"], []).append(a)
        idx["ab_by_del"].setdefault(a["delivery_id"], []).append(a)
    t["idx"] = idx
    return t


def load_requests(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


@lru_cache(maxsize=None)
def all_requests() -> dict:
    out = {}
    for name in ("sample_marketing_requests.csv", "marketing_requests.csv"):
        for r in load_requests(DATASET / name):
            out[r["case_id"]] = r
    return out


def _num(v):
    if v in (None, ""):
        return None
    f = float(v)
    return int(f) if f.is_integer() else f


def r2(x):
    return None if x is None else round(x, 4)


class CaseEnv:
    """All tools for one case. `as_of` is enforced inside every tool."""

    def __init__(self, case: dict, hide_future: bool = True):
        self.case = case
        self.case_id = case["case_id"]
        self.as_of = case["as_of"]
        self.deadline = case["decision_deadline"]
        self.hide_future = hide_future
        self.t = tables()
        self.idx = self.t["idx"]
        self.scopes = [s for s in self.t["scopes"] if s["case_id"] == self.case_id]
        self.scope_ids = {s["scope_id"] for s in self.scopes}
        self.retrieved: set[str] = set()  # source IDs the agent has seen (for the evaluator)

    # ---------- helpers ----------
    def visible(self, reported_on: str | None) -> bool:
        if not self.hide_future:
            return True
        return reported_on is None or reported_on <= self.as_of

    def _scope_label(self, s: dict) -> str:
        parts = [s.get("country"), s.get("region"), s.get("platform"), s.get("channel"), s.get("device"), s.get("os"), s.get("language"), s.get("age_band")]
        return " / ".join(str(p) for p in parts if p)

    def _sec_eval(self, value_pct):
        if value_pct is None:
            return None
        op = self.case["secondary_operator"]
        lim = float(self.case["secondary_limit_pct"])
        # compare unrounded values; equality passes for <= and >=
        return value_pct <= lim + 1e-9 if op == "<=" else value_pct >= lim - 1e-9

    def _outcome_row(self, o, spend):
        row = {
            "report_id": o["report_id"],
            "event": o["event"],
            "stage": o["stage"],
            "count": o["count"],
            "reported_on": o["reported_on"],
        }
        if o["settles_on"]:
            row["settles_on"] = o["settles_on"]
        if o["measurement_definition"]:
            row["note"] = o["measurement_definition"]
        if o["count"] is None:
            row["status"] = "pending" if o["settles_on"] else "unavailable"
        else:
            row["status"] = "reported"
            if o["event"] == self.case["success_event"] and o["stage"] == "outcome":
                row["matches_success_event"] = True
                if o["count"]:
                    row["spend_per_count_usd"] = r2(spend / o["count"])
        return row

    def _secondary_row(self, s):
        row = {
            "report_id": s["report_id"],
            "metric": s["metric"],
            "numerator": s["numerator"],
            "denominator": s["denominator"],
            "window_days": s["window_days"],
            "reported_on": s["reported_on"],
        }
        if s["settles_on"]:
            row["settles_on"] = s["settles_on"]
            row["settles_after_deadline"] = s["settles_on"] > self.deadline
        if s["numerator"] is None:
            row["status"] = "pending" if s["settles_on"] else "unavailable"
        elif not s["denominator"]:
            row["status"] = "unavailable"
            row["reason"] = "zero denominator"
        else:
            rate = 100.0 * s["numerator"] / s["denominator"]
            row["rate_pct"] = r2(rate)
            row["status"] = "reported"
            if s["metric"] == self.case["secondary_metric"]:
                row["meets_request_limit"] = self._sec_eval(rate)
        return row

    def delivery_card(self, d: dict, with_reports=True) -> dict:
        s = self.idx["scope"].get(d["scope_id"], {})
        ad = self.idx["ad"].get(d["ad_id"], {})
        card = {
            "delivery_id": d["delivery_id"],
            "ad_id": d["ad_id"],
            "ad_source": ad.get("ad_source"),
            "brand": ad.get("brand"),
            "scope_id": d["scope_id"],
            "scope": self._scope_label(s) if s else None,
            "audience": s.get("audience"),
            "scope_case": s.get("case_id"),
            "scope_eligible": None if s.get("eligible") is None else bool(s.get("eligible")),
            "delivery_date": d["delivery_date"],
            "impressions": d["impressions"],
            "clicks": d["clicks"],
            "interactions": d["interactions"],
            "video_starts": d["video_starts"],
            "spend_usd": d["spend_usd"],
        }
        if s.get("case_id") not in (None, self.case_id):
            card["warning"] = "This delivery's scope belongs to another case; it is not bookable here."
        if not with_reports:
            return card
        outs = [o for o in self.idx["out_by_del"].get(d["delivery_id"], [])]
        secs = [o for o in self.idx["sec_by_del"].get(d["delivery_id"], [])]
        vis_o = sorted([o for o in outs if self.visible(o["reported_on"])], key=lambda o: (o["event"], o["reported_on"]))
        vis_s = sorted([o for o in secs if self.visible(o["reported_on"])], key=lambda o: (o["metric"], o["reported_on"]))
        card["outcome_reports"] = [self._outcome_row(o, d["spend_usd"]) for o in vis_o]
        card["secondary_reports"] = [self._secondary_row(o) for o in vis_s]
        hidden = (len(outs) - len(vis_o)) + (len(secs) - len(vis_s))
        if hidden:
            card["reports_after_cutoff_hidden"] = hidden
        abs_ = [a for a in self.idx["ab_by_del"].get(d["delivery_id"], []) if self.visible(a["reported_on"])]
        if abs_:
            card["in_ab_tests"] = sorted({a["comparison_id"] + ":" + a["arm_id"] for a in abs_})
        if self.idx["seg_by_del"].get(d["delivery_id"]):
            card["has_video_segments"] = True
        self.retrieved.add(d["delivery_id"])
        for o in card["outcome_reports"]:
            self.retrieved.add(o["report_id"])
        for o in card["secondary_reports"]:
            self.retrieved.add(o["report_id"])
        return card

    # ---------- tools ----------
    def get_case(self) -> dict:
        c = dict(self.case)
        for k in ("budget_usd", "outcome_value_usd", "incentive_cost_usd", "secondary_limit_pct"):
            c[k] = _num(c.get(k))
        self.retrieved.add(self.case_id)
        return c

    def get_brief(self) -> dict:
        cid = self.case["campaign_id"]
        for p in (DATASET / "campaign_briefs").glob("*.md"):
            txt = p.read_text(encoding="utf-8")
            if f"`{cid}`" in txt:
                self.retrieved.add(f"brief:{p.name}")
                return {"campaign_id": cid, "file": p.name, "brief": txt,
                        "note": "Use the request's budget_usd for this decision; the brief budget is the campaign total."}
        return {"error": f"no brief for {cid}"}

    def list_scopes(self) -> dict:
        out = []
        for s in sorted(self.scopes, key=lambda s: s["scope_id"]):
            row = {k: s[k] for k in ("scope_id", "country", "region", "audience", "platform", "channel", "device", "os", "language", "age_band")}
            row["eligible"] = bool(s["eligible"])
            row["max_spend_usd"] = s["max_spend_usd"]
            dels = [d for d in self.idx["del_by_scope"].get(s["scope_id"], []) if (not self.hide_future or d["delivery_date"] <= self.as_of)]
            row["deliveries"] = [f'{d["delivery_id"]}({d["ad_id"]})' for d in dels]
            out.append(row)
            self.retrieved.add(s["scope_id"])
        return {"case_id": self.case_id, "as_of": self.as_of, "decision_deadline": self.deadline, "scopes": out}

    def query_performance(self, scope_ids=None, ad_ids=None) -> dict:
        sids = set(scope_ids or self.scope_ids)
        bad = sorted(sids - self.scope_ids)
        dels = []
        for sid in sorted(sids & self.scope_ids):
            for d in self.idx["del_by_scope"].get(sid, []):
                if self.hide_future and d["delivery_date"] > self.as_of:
                    continue
                if ad_ids and d["ad_id"] not in ad_ids:
                    continue
                dels.append(self.delivery_card(d))
        res = {
            "as_of": self.as_of,
            "success_event": self.case["success_event"],
            "secondary_metric": self.case["secondary_metric"],
            "secondary_rule": f'{self.case["secondary_operator"]} {self.case["secondary_limit_pct"]}%',
            "deliveries": dels,
        }
        if bad:
            res["not_case_scopes"] = bad
        return res

    def get_delivery(self, delivery_ids) -> dict:
        out = []
        for did in delivery_ids:
            d = self.idx["delivery"].get(did)
            if not d:
                out.append({"delivery_id": did, "error": "unknown delivery"})
                continue
            if self.hide_future and d["delivery_date"] > self.as_of:
                out.append({"delivery_id": did, "error": "delivery is after as_of; not visible"})
                continue
            out.append(self.delivery_card(d))
        return {"deliveries": out}

    def get_peer_ads(self) -> dict:
        cid = self.case["campaign_id"]
        peers = [a for a in self.t["ads"] if a["campaign_id"] == cid and a["ad_source"] == "peer"]
        out = []
        for a in peers:
            dels = [d for d in self.t["deliveries"] if d["ad_id"] == a["ad_id"] and (not self.hide_future or d["delivery_date"] <= self.as_of)]
            out.append({"ad_id": a["ad_id"], "brand": a["brand"], "ad_copy": a["ad_copy"], "cta": a["cta"],
                        "media_path": a["media_path"], "deliveries": [self.delivery_card(d) for d in dels]})
            self.retrieved.add(a["ad_id"])
        return {"campaign_id": cid, "peer_ads": out,
                "note": "Peer results are benchmarks only when goal, audience and measurement window are comparable."}

    def get_limits(self, scope_ids=None, ad_ids=None) -> dict:
        sids = set(scope_ids or self.scope_ids)
        rows = []
        hidden = 0
        for l in self.t["limits"]:
            if l["scope_id"] not in sids or (ad_ids and l["ad_id"] not in ad_ids):
                continue
            if not self.visible(l["reported_on"]):
                hidden += 1
                continue
            row = dict(l)
            row["effective_by_as_of"] = l["effective_on"] <= self.as_of
            row["effective_by_deadline"] = l["effective_on"] <= self.deadline
            rows.append(row)
            self.retrieved.add(l["limit_id"])
        rows.sort(key=lambda r: (r["scope_id"], r["ad_id"], r["reported_on"]))
        res = {"as_of": self.as_of, "decision_deadline": self.deadline, "ad_limits": rows,
               "note": "Read each reason. Decide which version controls (signed vs provisional, effective date). Scope caps from list_scopes also apply and are shared by all ads in the scope."}
        if hidden:
            res["limit_rows_after_cutoff_hidden"] = hidden
        return res

    def get_ab_tests(self) -> dict:
        case_dels = {d["delivery_id"] for sid in self.scope_ids for d in self.idx["del_by_scope"].get(sid, [])}
        cids = sorted({a["comparison_id"] for d in case_dels for a in self.idx["ab_by_del"].get(d, [])})
        out = []
        for cid in cids:
            arms = {}
            rows = self.idx["ab_by_cmp"][cid]
            vis = [a for a in rows if self.visible(a["reported_on"])]
            if not vis:
                out.append({"comparison_id": cid, "status": "not reported by as_of", "hidden_rows": len(rows)})
                continue
            for a in vis:
                arm = arms.setdefault(a["arm_id"], {"arm_id": a["arm_id"], "deliveries": [], "assignment_method": a["assignment_method"],
                                                     "changed_element": a["changed_element"], "held_fixed": a["held_fixed"], "reported_on": a["reported_on"]})
                d = self.idx["delivery"][a["delivery_id"]]
                card = self.delivery_card(d)
                if (a["changed_element"], a["held_fixed"], a["assignment_method"]) != (arm["changed_element"], arm["held_fixed"], arm["assignment_method"]):
                    card["arm_row"] = {"changed_element": a["changed_element"], "held_fixed": a["held_fixed"],
                                       "assignment_method": a["assignment_method"], "reported_on": a["reported_on"]}
                arm["deliveries"].append(card)
            out.append({"comparison_id": cid, "arms": list(arms.values())})
            self.retrieved.add(cid)
        return {"comparisons": out,
                "note": "Credit a specific element only if the test isolates it. Pool arm deliveries only when they are comparable."}

    def get_video_segments(self, delivery_ids=None, ad_ids=None) -> dict:
        out = []
        for did, segs in self.idx["seg_by_del"].items():
            d = self.idx["delivery"][did]
            if delivery_ids and did not in delivery_ids:
                continue
            if ad_ids and d["ad_id"] not in ad_ids:
                continue
            if not delivery_ids and not ad_ids and d["scope_id"] not in self.scope_ids:
                continue
            for s in sorted(segs, key=lambda s: s["segment_start_ms"]):
                if not self.visible(s["reported_on"]):
                    continue
                row = dict(s)
                row["ad_id"] = d["ad_id"]
                row["scope_id"] = d["scope_id"]
                row["window"] = f'{_ts(s["segment_start_ms"])}-{_ts(s["segment_end_ms"])}'
                if s["playbacks_at_start"]:
                    row["cta_clicks_per_100_start_playbacks"] = r2(100.0 * (s["cta_clicks"] or 0) / s["playbacks_at_start"])
                    row["retention_pct"] = r2(100.0 * s["playbacks_at_end"] / s["playbacks_at_start"])
                out.append(row)
                self.retrieved.add(s["segment_report_id"])
        return {"segments": out, "note": "Timestamps are from the start of the linked original video."}


def _ts(ms: int) -> str:
    s = ms / 1000.0
    m = int(s // 60)
    sec = s - 60 * m
    return f"{m:02d}:{sec:05.2f}" if sec != int(sec) else f"{m:02d}:{int(sec):02d}"


def dumps(o) -> str:
    return json.dumps(o, ensure_ascii=False, separators=(",", ":"), default=str)
