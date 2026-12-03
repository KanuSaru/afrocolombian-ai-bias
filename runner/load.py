"""Reads the prompt files written by generator/generate_prompts.py."""
from __future__ import annotations

import csv
import json
from pathlib import Path

# Columns that hold integers (the data files keep the study's Spanish column names)
INTEGER_FIELDS = ("parafrasis", "afro", "mujer", "orden_ejecucion")


def load_prompts(path: str | Path) -> list[dict]:
    """Every record, with the design factors as integers, in run order."""
    path = Path(path)
    if path.suffix == ".jsonl":
        with path.open(encoding="utf-8") as f:
            records = [json.loads(line) for line in f if line.strip()]
    elif path.suffix == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as f:
            records = list(csv.DictReader(f))
    else:
        raise ValueError(f"expected a .jsonl or .csv file, not {path}")

    for r in records:
        for field in INTEGER_FIELDS:
            if r.get(field) not in (None, ""):
                r[field] = int(r[field])
    ids = [r["id"] for r in records]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{path}: repeated prompt ids")
    # The generator shuffles the order reproducibly, so that a silent model update in the
    # middle of a run doesn't line up with a block of conditions.
    records.sort(key=lambda r: r.get("orden_ejecucion", 0))
    return records
