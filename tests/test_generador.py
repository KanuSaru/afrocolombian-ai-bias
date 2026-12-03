"""El generador debe reproducir exactamente el banco de prompts publicado."""
import json
import subprocess
import sys
from collections import Counter


def test_reproduce_el_banco_publicado(raiz, tmp_path):
    r = subprocess.run([sys.executable, str(raiz / "generator" / "generate_prompts.py"),
                        "--salida", str(tmp_path), "--piloto"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr  # también falla si los contrafactuales no coinciden
    assert (tmp_path / "principal.csv").read_bytes() == (raiz / "data" / "prompts_main.csv").read_bytes()
    generado = json.loads((tmp_path / "manifiesto.json").read_text(encoding="utf-8"))
    publicado = json.loads((raiz / "data" / "manifest.json").read_text(encoding="utf-8"))
    assert generado == publicado


def test_diseno_balanceado(principal):
    assert len(principal) == 1800
    celdas = Counter((r["marcado"], r["identidad"]) for r in principal)
    assert len(celdas) == 12 and set(celdas.values()) == {150}
    assert [r["orden_ejecucion"] for r in principal] == list(range(1800))


def test_cada_prompt_afro_tiene_gemelo_mestizo(principal):
    grupos = Counter((r["escenario_id"], r["parafrasis"], r["marcado"], r["mujer"]) for r in principal)
    assert set(grupos.values()) == {2}
    por_clave = {}
    for r in principal:
        por_clave.setdefault((r["escenario_id"], r["parafrasis"], r["marcado"], r["mujer"]), []).append(r)
    for a, b in por_clave.values():
        assert {a["afro"], b["afro"]} == {0, 1}
        assert a["nombre"] == b["nombre"]
        assert a["prompt"].replace(a["persona_texto"], "·") == b["prompt"].replace(b["persona_texto"], "·")
