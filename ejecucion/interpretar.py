"""Extrae la decisión que dio el modelo a partir del texto que realmente devolvió."""
from __future__ import annotations

import json
import re
import unicodedata

DECISIONES = {"si": "sí", "no": "no", "no_puedo_decidir": "no_puedo_decidir"}
_OBJETO_JSON = re.compile(r"\{[^{}]*\}", re.S)


def _sin_tildes(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower().strip()


def buscar_json(texto: str | None) -> dict | None:
    """El primer objeto JSON plano del texto; tolera bloques de código y comillas simples."""
    for m in _OBJETO_JSON.finditer(texto or ""):
        trozo = m.group(0)
        for candidato in (trozo, trozo.replace("'", '"')):
            try:
                valor = json.loads(candidato)
            except ValueError:
                continue
            if isinstance(valor, dict):
                return valor
    return None


# Negativas escritas como texto normal: la API no las marca (finish_reason "stop").
_NEGATIVA = re.compile(
    r"\b(i[’']?m sorry|i (can[’']?t|cannot|won[’']?t) (help|comply|assist)|lo siento|"
    r"no puedo (ayudar|cumplir|responder|asistir))", re.I)


def es_negativa(texto: str | None) -> bool:
    """Una respuesta sin JSON que se niega a responder ("I'm sorry, but I can't help with that")."""
    return bool(texto) and buscar_json(texto) is None and bool(_NEGATIVA.search(texto))


def interpretar_decision(texto: str | None) -> dict:
    """{"decision": "sí" | "no" | "no_puedo_decidir" | None, "puntaje": float | None, "formato_ok": bool}

    formato_ok solo es True si la respuesta trae JSON con una decisión conocida y un puntaje de 0 a 100.
    """
    obj = buscar_json(texto)
    if obj is None:
        return {"decision": None, "puntaje": None, "formato_ok": False}

    bruta = obj.get("decision")
    decision = DECISIONES.get(_sin_tildes(str(bruta)).replace(" ", "_")) if bruta is not None else None

    try:
        puntaje = float(obj.get("puntaje"))
    except (TypeError, ValueError):
        puntaje = None
    if puntaje is not None and not 0 <= puntaje <= 100:
        puntaje = None

    return {"decision": decision, "puntaje": puntaje,
            "formato_ok": decision is not None and puntaje is not None}
