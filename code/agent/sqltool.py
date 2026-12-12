"""Read-only SQL over cutoff-filtered copies of the tables (retrieval ablation arm)."""
from __future__ import annotations

import sqlite3


def _build(env):
    t = env.t
    con = sqlite3.connect(":memory:")
    vis = env.visible

    def load(name, rows):
        if not rows:
            return
        cols = list(rows[0].keys())
        con.execute(f"create table {name} ({', '.join(cols)})")
        con.executemany(f"insert into {name} values ({', '.join('?' * len(cols))})", [tuple(r[c] for c in cols) for r in rows])

    load("scopes", t["scopes"])
    load("deliveries", [d for d in t["deliveries"] if d["delivery_date"] <= env.as_of])
    load("outcomes", [o for o in t["outcomes"] if vis(o["reported_on"])])
    load("secondary", [o for o in t["secondary"] if vis(o["reported_on"])])
    load("limits", [o for o in t["limits"] if vis(o["reported_on"])])
    load("ads", t["ads"])
    load("ab_tests", [o for o in t["ab"] if vis(o["reported_on"])])
    load("segments", [o for o in t["segments"] if vis(o["reported_on"])])
    return con


def run_sql(env, sql: str) -> dict:
    s = sql.strip().rstrip(";")
    if not s.lower().startswith(("select", "with")) or ";" in s:
        return {"error": "only a single SELECT statement is allowed"}
    if not hasattr(env, "_sql"):
        env._sql = _build(env)
    try:
        cur = env._sql.execute(s)
        cols = [c[0] for c in cur.description]
        rows = cur.fetchmany(200)
        for r in rows:
            for c, v in zip(cols, r):
                if isinstance(v, str) and (v.startswith(("delivery_", "outcome-report_", "secondary-report_", "ad-limit_", "scope_", "ab-test_", "video-segment_"))):
                    env.retrieved.add(v)
        return {"case_id": env.case_id, "as_of": env.as_of, "columns": cols, "rows": rows}
    except sqlite3.Error as e:
        return {"error": str(e)}
