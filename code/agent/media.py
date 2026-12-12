"""Creative inspection: cached media cards plus targeted questions to a vision model.

Videos go to muse-ember-1.1 natively (it reads mp4 with audio). Images can go to any of the three models.
Cards are built once per media file and cached in code/cache/media_cards.json.
"""
from __future__ import annotations

import base64
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .data import DATASET, tables
from .llm import ChatClient

CACHE = Path(__file__).resolve().parents[1] / "cache" / "media_cards.json"
_lock = threading.Lock()

VIDEO_PROMPT = (
    "You are auditing a paid-social ad video. Return JSON only with keys: "
    "duration_s, scenes (list of {start:'mm:ss', end:'mm:ss', visual, on_screen_text, audio}), "
    "product_or_demo_first_shown_at, cta_or_offer_lines (list of {at, text}), people, objects, brand_marks, "
    "summary. Use exact timestamps from the start of the video and quote on-screen text exactly."
)
IMAGE_PROMPT = (
    "You are auditing a paid-social ad image. Return JSON only with keys: "
    "visible_text (exact quotes, in reading order), headline, offer_or_incentives (list), cta, people, objects, "
    "background, layout, product_count_and_variants, summary."
)


def _media_part(path: Path) -> dict:
    data = base64.b64encode(path.read_bytes()).decode()
    if path.suffix.lower() == ".mp4":
        return {"type": "video_url", "video_url": {"url": "data:video/mp4;base64," + data}}
    return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + data}}


def _parse_json(text: str):
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    try:
        return json.loads(text[text.find("{"): text.rfind("}") + 1])
    except Exception:  # noqa: BLE001
        return {"raw": text}


def split_paths(media_path: str | None) -> list[str]:
    """A media_path cell can hold a gallery: several image paths separated by newlines."""
    return [x.strip() for x in (media_path or "").splitlines() if x.strip()]


def load_cards() -> dict:
    if CACHE.exists():
        return json.loads(CACHE.read_text(encoding="utf-8"))
    return {}


def save_cards(cards: dict):
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cards, ensure_ascii=False, indent=1), encoding="utf-8")


def build_card(media_path: str, ledger=None, provider="muse") -> dict:
    p = DATASET / media_path
    if not p.exists():
        return {"missing": True, "note": "media file not present in dataset/media"}
    is_video = p.suffix.lower() == ".mp4"
    if is_video:
        provider = "muse"  # only muse-ember reads video natively
    client = ChatClient(provider, ledger=ledger, case_id="media_cards", tag="media_card", reasoning_effort="low")
    msg = [{"role": "user", "content": [{"type": "text", "text": VIDEO_PROMPT if is_video else IMAGE_PROMPT}, _media_part(p)]}]
    j = client.chat(msg, max_tokens=6000)
    card = _parse_json(j["choices"][0]["message"].get("content"))
    card["kind"] = "video" if is_video else "image"
    card["described_by"] = client.p["model"]
    return card


def build_all(ledger=None, workers=6, provider="muse") -> dict:
    cards = load_cards()
    paths = sorted({x for a in tables()["ads"] for x in split_paths(a["media_path"])})
    todo = [p for p in paths if p not in cards or "error" in cards[p] or cards[p].get("missing")]

    def one(p):
        try:
            c = build_card(p, ledger, provider)
        except Exception as e:  # noqa: BLE001
            c = {"error": str(e)[:200]}
        with _lock:
            cards[p] = c
        return p

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, todo))
    save_cards(cards)
    return cards


class CreativeInspector:
    def __init__(self, ledger=None, case_id="", enabled=True, vision_provider="muse"):
        self.cards = load_cards()
        self.ledger = ledger
        self.case_id = case_id
        self.enabled = enabled
        self.vision_provider = vision_provider

    def __call__(self, env, ad_ids: list[str], question: str | None = None) -> dict:
        out = []
        idx = tables()["idx"]
        for ad_id in ad_ids:
            a = idx["ad"].get(ad_id)
            if not a:
                out.append({"ad_id": ad_id, "error": "unknown ad"})
                continue
            env.retrieved.add(ad_id)
            row = {"ad_id": ad_id, "campaign_id": a["campaign_id"], "ad_source": a["ad_source"], "brand": a["brand"],
                   "ad_copy": a["ad_copy"], "cta": a["cta"], "media_path": a["media_path"] or None}
            if not a["media_path"]:
                row["media"] = "text-only ad (no media attached)"
            elif not self.enabled:
                row["media"] = "media inspection disabled in this configuration"
            else:
                paths = split_paths(a["media_path"])
                if len(paths) > 1:
                    row["media"] = f"gallery of {len(paths)} images, in display order"
                    row["media_cards"] = [{"frame": i + 1, "path": x, **self.cards.get(x, {"note": "no cached card"})} for i, x in enumerate(paths)]
                else:
                    row["media_card"] = self.cards.get(paths[0], {"note": "no cached card"})
                files = [DATASET / x for x in paths if (DATASET / x).exists()]
                if question and files:
                    prov = "muse" if any(f.suffix.lower() == ".mp4" for f in files) else self.vision_provider
                    client = ChatClient(prov, ledger=self.ledger, case_id=self.case_id, tag="inspect_media", reasoning_effort="low")
                    lead = "Answer precisely about this ad creative. Cite exact timestamps (mm:ss from the video start) or exact visible text."
                    if len(files) > 1:
                        lead += f" The creative is a gallery of {len(files)} images shown in order; name the image number you cite."
                    msg = [{"role": "user", "content": [{"type": "text", "text": lead + " Question: " + question}] + [_media_part(f) for f in files]}]
                    try:
                        j = client.chat(msg, max_tokens=4000)
                        row["answer"] = j["choices"][0]["message"].get("content")
                    except Exception as e:  # noqa: BLE001
                        row["answer_error"] = str(e)[:200]
            out.append(row)
        return {"creatives": out}
