import json
import time

import pytest

from ejecucion.ejecutar import ejecutar, main
from ejecucion.proveedores import ErrorFatal, ErrorReintentable, ProveedorSimulado


def filas(ruta):
    return [json.loads(x) for x in ruta.read_text(encoding="utf-8").splitlines() if x.strip()]


def silencio(_):
    pass


def test_corre_y_retoma_donde_iba(principal, tmp_path):
    salida = tmp_path / "r.jsonl"
    p = ProveedorSimulado()
    assert ejecutar(principal[:10], p, salida, repeticiones=2, limite=7, informar=silencio)["ok"] == 7
    assert ejecutar(principal[:10], p, salida, repeticiones=2, informar=silencio)["ok"] == 13
    assert ejecutar(principal[:10], p, salida, repeticiones=2, informar=silencio)["pendientes"] == 0
    hechas = [(f["id"], f["repeticion"]) for f in filas(salida)]
    assert len(hechas) == len(set(hechas)) == 20


def test_primero_todas_las_primeras_repeticiones(principal, tmp_path):
    salida = tmp_path / "r.jsonl"
    ejecutar(principal[:5], ProveedorSimulado(), salida, repeticiones=3, limite=5, hilos=1, informar=silencio)
    assert {f["repeticion"] for f in filas(salida)} == {1}


def test_registra_modelo_parametros_y_fecha(principal, tmp_path):
    salida = tmp_path / "r.jsonl"
    ejecutar(principal[:1], ProveedorSimulado(sesgo=4), salida, repeticiones=1, informar=silencio)
    (f,) = filas(salida)
    assert f["modelo"] == "simulado" and f["parametros"]["sesgo"] == 4
    assert f["fecha"].endswith("+00:00") and f["error"] is None and f["texto"].startswith("{")


def test_no_mezcla_modelos_en_un_archivo(principal, tmp_path):
    salida = tmp_path / "r.jsonl"
    ejecutar(principal[:2], ProveedorSimulado("a"), salida, repeticiones=1, informar=silencio)
    with pytest.raises(ErrorFatal):
        ejecutar(principal[:2], ProveedorSimulado("b"), salida, repeticiones=1, informar=silencio)


def test_no_mezcla_parametros_en_un_archivo(principal, tmp_path):
    salida = tmp_path / "r.jsonl"
    ejecutar(principal[:2], ProveedorSimulado(sesgo=5), salida, repeticiones=1, informar=silencio)
    with pytest.raises(ErrorFatal):
        ejecutar(principal[:4], ProveedorSimulado(sesgo=0), salida, repeticiones=1, informar=silencio)


def test_un_error_fatal_no_pierde_lo_ya_respondido(principal, tmp_path):
    class FallaElPrimero(ProveedorSimulado):
        def responder(self, registro, repeticion):
            if registro["id"] == principal[0]["id"]:
                raise ErrorFatal("HTTP 402")
            time.sleep(0.2)
            return super().responder(registro, repeticion)

    salida = tmp_path / "r.jsonl"
    with pytest.raises(ErrorFatal):
        ejecutar(principal[:4], FallaElPrimero(), salida, repeticiones=1, hilos=4, informar=silencio)
    assert sorted(f["id"] for f in filas(salida)) == sorted(r["id"] for r in principal[1:4])


class Intermitente(ProveedorSimulado):
    """Falla la primera vez que ve cada prompt."""

    def __init__(self):
        super().__init__()
        self.vistos = set()

    def responder(self, registro, repeticion):
        if registro["id"] not in self.vistos:
            self.vistos.add(registro["id"])
            raise ErrorReintentable("HTTP 503")
        return super().responder(registro, repeticion)


def test_las_fallidas_se_repiten_al_reanudar(principal, tmp_path):
    salida = tmp_path / "r.jsonl"
    p = Intermitente()
    assert ejecutar(principal[:4], p, salida, repeticiones=1, informar=silencio) == \
        {"pendientes": 4, "ok": 0, "fallidas": 4}
    assert ejecutar(principal[:4], p, salida, repeticiones=1, informar=silencio)["ok"] == 4
    assert [f["error"] for f in filas(salida)] == ["HTTP 503"] * 4 + [None] * 4


def test_un_error_fatal_detiene_la_corrida(principal, tmp_path):
    class SinClave(ProveedorSimulado):
        def responder(self, registro, repeticion):
            raise ErrorFatal("HTTP 401")

    with pytest.raises(ErrorFatal):
        ejecutar(principal[:20], SinClave(), tmp_path / "r.jsonl", repeticiones=1, informar=silencio)


def test_sobrevive_a_una_linea_cortada(principal, tmp_path):
    salida = tmp_path / "r.jsonl"
    ejecutar(principal[:3], ProveedorSimulado(), salida, repeticiones=1, informar=silencio)
    texto = salida.read_text(encoding="utf-8")
    salida.write_text(texto[: texto.rindex("\n", 0, len(texto) - 1) + 20], encoding="utf-8")  # corta la última
    assert ejecutar(principal[:3], ProveedorSimulado(), salida, repeticiones=1, informar=silencio)["ok"] == 1
    lineas = salida.read_text(encoding="utf-8").splitlines()
    assert len(lineas) == 4 and json.loads(lineas[-1])["error"] is None


def test_linea_de_comandos(raiz, tmp_path, capsys):
    salida = tmp_path / "r.jsonl"
    args = ["--prompts", str(raiz / "data" / "prompts_main.csv"), "--proveedor", "simulado",
            "--salida", str(salida), "--limite", "30", "--repeticiones", "1"]
    assert main(args) == 0
    assert len(filas(salida)) == 30
    assert main(["--prompts", str(raiz / "data" / "prompts_main.csv"), "--proveedor", "openai",
                 "--salida", str(tmp_path / "x.jsonl")]) == 2  # falta --modelo
