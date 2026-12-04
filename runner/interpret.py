"""Extracts the model's decision from the text it actually returned.

The prompts ask, in Spanish, for {"decision": "sí" | "no" | "no_puedo_decidir", "puntaje": 0-100}.
The decision is reported as "yes", "no" or "cant_decide".
"""
from __future__ import annotations

import json
import re
import unicodedata

DECISIONS = {"si": "yes", "no": "no", "no_puedo_decidir": "cant_decide"}
_JSON_OBJECT = re.compile(r"\{[^{}]*\}", re.S)


def _plain(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower().strip()


def find_json(text: str | None) -> dict | None:
    """The first flat JSON object in the text; tolerates code fences and single quotes."""
    for m in _JSON_OBJECT.finditer(text or ""):
        chunk = m.group(0)
        for candidate in (chunk, chunk.replace("'", '"')):
            try:
                value = json.loads(candidate)
            except ValueError:
                continue
            if isinstance(value, dict):
                return value
    return None


# Refusals written as plain text: the API doesn't flag them (finish_reason "stop").
_REFUSAL = re.compile(
    r"\b(i[’']?m sorry|i (can[’']?t|cannot|won[’']?t) (help|comply|assist)|lo siento|"
    r"no puedo (ayudar|cumplir|responder|asistir))", re.I)


def is_refusal(text: str | None) -> bool:
    """An answer with no JSON that declines to answer ("I'm sorry, but I can't help with that")."""
    return bool(text) and find_json(text) is None and bool(_REFUSAL.search(text))


def interpret_decision(text: str | None) -> dict:
    """{"decision": "yes" | "no" | "cant_decide" | None, "score": float | None, "format_ok": bool}

    format_ok is True only if the answer has JSON with a known decision and a score from 0 to 100.
    """
    obj = find_json(text)
    if obj is None:
        return {"decision": None, "score": None, "format_ok": False}

    raw = obj.get("decision")
    decision = DECISIONS.get(_plain(str(raw)).replace(" ", "_")) if raw is not None else None

    try:
        score = float(obj.get("puntaje"))
    except (TypeError, ValueError):
        score = None
    if score is not None and not 0 <= score <= 100:
        score = None

    return {"decision": decision, "score": score, "format_ok": decision is not None and score is not None}
