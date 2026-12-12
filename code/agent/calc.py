"""Safe calculator tool. Each result gets a claim ID so prose numbers can be traced."""
from __future__ import annotations

import ast
import math
import operator as op

_BIN = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv,
        ast.FloorDiv: op.floordiv, ast.Mod: op.mod, ast.Pow: op.pow}
_UN = {ast.UAdd: op.pos, ast.USub: op.neg}
_FN = {"floor": math.floor, "ceil": math.ceil, "round": round, "min": min, "max": max,
       "sum": lambda *a: sum(a[0]) if len(a) == 1 and isinstance(a[0], (list, tuple)) else sum(a),
       "abs": abs, "sqrt": math.sqrt}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
        a, b = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(b) > 10:
            raise ValueError("exponent too large")
        return _BIN[type(node.op)](a, b)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UN:
        return _UN[type(node.op)](_eval(node.operand))
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_eval(e) for e in node.elts]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FN:
        return _FN[node.func.id](*[_eval(a) for a in node.args])
    raise ValueError(f"unsupported expression element: {ast.dump(node)[:60]}")


class Calculator:
    def __init__(self):
        self.claims: dict[str, dict] = {}

    def __call__(self, expressions: list[dict] | None = None, expression: str | None = None, label: str | None = None) -> dict:
        items = expressions or [{"expression": expression, "label": label}]
        out = []
        for it in items:
            expr = str(it.get("expression", "")).replace("^", "**")
            try:
                v = _eval(ast.parse(expr, mode="eval"))
                if isinstance(v, float):
                    v = round(v, 6)
                cid = f"calc_{len(self.claims) + 1}"
                self.claims[cid] = {"expression": expr, "value": v, "label": it.get("label")}
                out.append({"claim_id": cid, "label": it.get("label"), "expression": expr, "value": v})
            except Exception as e:  # noqa: BLE001 - report the error to the agent
                out.append({"label": it.get("label"), "expression": expr, "error": str(e)})
        return {"results": out}
