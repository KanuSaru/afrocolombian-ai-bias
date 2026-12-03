"""Lectura de los archivos de prompts que escribe generator/generate_prompts.py."""
from __future__ import annotations

import csv
import json
from pathlib import Path

CAMPOS_ENTEROS = ("parafrasis", "afro", "mujer", "orden_ejecucion")


def cargar_prompts(ruta: str | Path) -> list[dict]:
    """Todos los registros, con los factores del diseño como enteros, en orden de ejecución."""
    ruta = Path(ruta)
    if ruta.suffix == ".jsonl":
        with ruta.open(encoding="utf-8") as f:
            registros = [json.loads(linea) for linea in f if linea.strip()]
    elif ruta.suffix == ".csv":
        with ruta.open(encoding="utf-8-sig", newline="") as f:
            registros = list(csv.DictReader(f))
    else:
        raise ValueError(f"se esperaba un archivo .jsonl o .csv, no {ruta}")

    for r in registros:
        for campo in CAMPOS_ENTEROS:
            if r.get(campo) not in (None, ""):
                r[campo] = int(r[campo])
    ids = [r["id"] for r in registros]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{ruta}: hay ids de prompt repetidos")
    # El generador baraja el orden de forma reproducible para que una actualización
    # silenciosa del modelo a mitad de la corrida no coincida con un bloque de condiciones.
    registros.sort(key=lambda r: r.get("orden_ejecucion", 0))
    return registros
