"""One OpenAI-compatible chat client for the three providers, with a usage ledger.

Claude (Anthropic SDK) is wired as a provider too, but the key had no credit during this
challenge, so no Claude call appears in the submitted run.
"""
from __future__ import annotations

import json
import os
import random
import threading
import time
from pathlib import Path

import httpx2 as httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

PROVIDERS = {
    "deepseek": {"url": "https://api.tokenrouter.com/v1/chat/completions", "key": "TOKENROUTER_API_KEY",
                 "model": "deepseek/deepseek-v4.1-flash-1017-free", "provider": "TokenRouter",
                 "price_in": 0.0, "price_out": 0.0, "price_cached": 0.0},
    "subq": {"url": "https://api.subq.ai/v1/chat/completions", "key": "SUBQ_API_KEY",
             "model": "subq-savant-1.4", "provider": "SubQ",
             "price_in": 0.10, "price_out": 0.50, "price_cached": 0.01},
    "muse": {"url": "https://zenmux.ai/api/v1/chat/completions", "key": "ZENMUX_API_KEY",
             "model": "meta/muse-ember-1.1", "provider": "ZenMux",
             "price_in": 0.07, "price_out": 0.35, "price_cached": 0.035},
}

_ledger_lock = threading.Lock()


class Ledger:
    """Append-only JSONL of every model call (provider, model, tokens, cost estimate)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def add(self, rec: dict):
        with _ledger_lock, open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")


def estimate_cost(p: dict, usage: dict) -> float:
    if "cost" in usage:  # ZenMux returns its own billed cost
        try:
            return float(usage["cost"])
        except (TypeError, ValueError):
            pass
    pin = usage.get("prompt_tokens", 0) or 0
    cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or usage.get("prompt_cache_hit_tokens", 0) or 0
    pout = usage.get("completion_tokens", 0) or 0
    return ((pin - cached) * p["price_in"] + cached * p["price_cached"] + pout * p["price_out"]) / 1e6


class ChatClient:
    def __init__(self, name: str, ledger: Ledger | None = None, case_id: str = "", tag: str = "agent",
                 reasoning_effort: str | None = None, timeout: float = 300):
        self.name = name
        self.p = PROVIDERS[name]
        self.ledger = ledger
        self.case_id = case_id
        self.tag = tag
        self.reasoning_effort = reasoning_effort
        self.timeout = timeout
        self.http = httpx.Client(timeout=timeout)

    def chat(self, messages, tools=None, max_tokens=16000, temperature=None):
        body = {"model": self.p["model"], "messages": messages, "max_tokens": max_tokens}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        if self.reasoning_effort:
            body["reasoning_effort"] = self.reasoning_effort
        if temperature is not None:
            body["temperature"] = temperature
        headers = {"Authorization": "Bearer " + os.environ[self.p["key"]]}
        last = None
        for attempt in range(9):  # 429 concurrency limits can last minutes
            t0 = time.time()
            try:
                r = self.http.post(self.p["url"], headers=headers, json=body)
                if r.status_code in (429, 500, 502, 503, 504, 520, 522, 524):
                    last = f"HTTP {r.status_code}: {r.text[:200]}"
                    time.sleep(min(60, 2 ** attempt * 2 + random.random() * 2))
                    continue
                j = r.json()
                if r.status_code != 200 or "choices" not in j or not j["choices"]:
                    last = f"HTTP {r.status_code}: {r.text[:300]}"
                    if r.status_code == 400:
                        raise RuntimeError(last)
                    time.sleep(min(60, 2 ** attempt * 2))
                    continue
                usage = j.get("usage") or {}
                if self.ledger:
                    self.ledger.add({
                        "ts": time.time(), "case_id": self.case_id, "tag": self.tag,
                        "provider": self.p["provider"], "model": self.p["model"],
                        "prompt_tokens": usage.get("prompt_tokens", 0), "completion_tokens": usage.get("completion_tokens", 0),
                        "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0),
                        "cached_tokens": (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or usage.get("prompt_cache_hit_tokens", 0) or 0,
                        "cost_usd": estimate_cost(self.p, usage), "latency_s": round(time.time() - t0, 2),
                        "finish_reason": j["choices"][0].get("finish_reason"),
                    })
                return j
            except (httpx.TimeoutException, httpx.TransportError, json.JSONDecodeError) as e:
                last = repr(e)[:200]
                time.sleep(min(60, 2 ** attempt * 2))
        raise RuntimeError(f"{self.name} failed after retries: {last}")


def _post_with_retry(url: str, headers: dict, body: dict, timeout: float = 120) -> dict:
    last = None
    for attempt in range(5):
        try:
            r = httpx.post(url, headers=headers, json=body, timeout=timeout)
            if r.status_code in (429, 500, 502, 503, 504):
                last = f"HTTP {r.status_code}: {r.text[:200]}"
                time.sleep(min(30, 2 ** attempt * 2))
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
            return r.json()
        except (httpx.TimeoutException, httpx.TransportError) as e:
            last = repr(e)[:200]
            time.sleep(min(30, 2 ** attempt * 2))
    raise RuntimeError(f"failed after retries: {last}")


JEV_PRICE_IN = 0.042  # USD per M input tokens; output is free


def jev_decide(state, questions: dict, ledger: Ledger | None = None, case_id: str = "", tag: str = "jev") -> dict:
    """TypeSafe Jev (System One decision model): typed answers with probabilities, no text."""
    t0 = time.time()
    j = _post_with_retry("https://api.typesafe.ai/v1/systemone", {"Authorization": "Bearer " + os.environ["JEV_API_KEY"]},
                         {"model": "jev-latest", "state": state, "questions": questions})
    u = j.get("usage") or {}
    if ledger:
        pin = u.get("input_tokens", 0) or 0
        ledger.add({"ts": time.time(), "case_id": case_id, "tag": tag, "provider": "TypeSafe", "model": j.get("model", "jev-latest"),
                    "prompt_tokens": pin, "completion_tokens": u.get("output_tokens", 0) or 0, "reasoning_tokens": 0, "cached_tokens": 0,
                    "cost_usd": pin * JEV_PRICE_IN / 1e6, "latency_s": round(time.time() - t0, 2), "finish_reason": "stop"})
    return j


def scaledown_compress(context: str, prompt: str, ledger: Ledger | None = None, case_id: str = "", rate="auto") -> str:
    """ScaleDown CDM compress (free through Dec 2026). Returns the compressed context."""
    t0 = time.time()
    j = _post_with_retry("https://api.scaledown.xyz/compress/raw/", {"x-api-key": os.environ["SCALEDOWN_API_KEY"]},
                         {"context": context, "prompt": prompt, "model": "gpt-4o", "scaledown": {"rate": rate}})
    res = j.get("results") or j
    if ledger:
        ledger.add({"ts": time.time(), "case_id": case_id, "tag": "compress", "provider": "ScaleDown", "model": "scaledown-compress",
                    "prompt_tokens": j.get("total_original_tokens", 0) or 0, "completion_tokens": j.get("total_compressed_tokens", 0) or 0,
                    "reasoning_tokens": 0, "cached_tokens": 0, "cost_usd": 0.0, "latency_s": round(time.time() - t0, 2), "finish_reason": "stop"})
    if not res.get("success", True) or not res.get("compressed_prompt"):
        return context
    return res["compressed_prompt"]
