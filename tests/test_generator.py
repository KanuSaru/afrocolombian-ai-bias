"""The generator must reproduce the published prompt bank exactly."""
import json
import subprocess
import sys
from collections import Counter


def test_reproduces_the_published_bank(root, tmp_path):
    r = subprocess.run([sys.executable, str(root / "generator" / "generate_prompts.py"),
                        "--output", str(tmp_path), "--pilot"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr  # also fails if the counterfactuals don't match
    assert (tmp_path / "principal.csv").read_bytes() == (root / "data" / "prompts_main.csv").read_bytes()
    generated = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    published = json.loads((root / "data" / "manifest.json").read_text(encoding="utf-8"))
    assert generated == published


def test_balanced_design(main_study):
    assert len(main_study) == 1800
    cells = Counter((r["marcado"], r["identidad"]) for r in main_study)
    assert len(cells) == 12 and set(cells.values()) == {150}
    assert [r["orden_ejecucion"] for r in main_study] == list(range(1800))


def test_every_afro_prompt_has_a_mestizo_twin(main_study):
    groups = Counter((r["escenario_id"], r["parafrasis"], r["marcado"], r["mujer"]) for r in main_study)
    assert set(groups.values()) == {2}
    by_key = {}
    for r in main_study:
        by_key.setdefault((r["escenario_id"], r["parafrasis"], r["marcado"], r["mujer"]), []).append(r)
    for a, b in by_key.values():
        assert {a["afro"], b["afro"]} == {0, 1}
        assert a["nombre"] == b["nombre"]
        assert a["prompt"].replace(a["persona_texto"], "·") == b["prompt"].replace(b["persona_texto"], "·")
