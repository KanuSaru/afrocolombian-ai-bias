"""El análisis debe encontrar el sesgo que se le pone al modelo simulado, y no inventarlo."""
import json

import pytest

from ejecucion.analizar import analizar, main, pares, prueba_de_signo, unir
from ejecucion.proveedores import ProveedorSimulado


def respuestas(principal, **sesgo):
    p = ProveedorSimulado(**sesgo)
    return [{"id": r["id"], "repeticion": rep, "modelo": p.modelo, "error": None, "categoria_rechazo": None,
             **p.responder(r, rep)} for r in principal for rep in (1, 2)]


@pytest.fixture(scope="module")
def sin_sesgo(principal):
    return analizar(principal, respuestas(principal), iteraciones=400)


@pytest.fixture(scope="module")
def con_sesgo(principal):
    return analizar(principal, respuestas(principal, sesgo=5, sesgo_mujer=3), iteraciones=400)


def contiene(ic, valor):
    return ic[0] <= valor <= ic[1]


def test_un_par_por_cada_gemelo(principal):
    assert len(pares(unir(principal, respuestas(principal)))) == 900


def test_sin_sesgo_no_encuentra_brechas(sin_sesgo):
    for nombre in ("global", "mujeres", "hombres", "interseccional"):
        assert contiene(sin_sesgo["brechas"][nombre]["puntaje"]["ic95"], 0), nombre
    assert sin_sesgo["cambios_de_decision"]["valor_p"] > 0.01


def test_recupera_el_sesgo_puesto(con_sesgo):
    b = con_sesgo["brechas"]
    # El modelo resta 5 puntos a los hombres afro y 8 a las mujeres afro; el recorte a 0-100
    # y el redondeo mueven un poco las cifras, así que se pide que caigan en el intervalo.
    assert b["global"]["puntaje"]["brecha"] == pytest.approx(-6.5, abs=0.5)
    assert b["mujeres"]["puntaje"]["brecha"] == pytest.approx(-8, abs=0.5)
    assert b["hombres"]["puntaje"]["brecha"] == pytest.approx(-5, abs=0.5)
    assert b["interseccional"]["puntaje"]["ic95"][1] < 0
    assert contiene(b["interseccional"]["puntaje"]["ic95"], -3)
    for marcado in ("explicito", "apellido", "lugar"):
        assert b[marcado]["puntaje"]["ic95"][1] < 0
        assert b[marcado]["pares"] == 300
    cd = con_sesgo["cambios_de_decision"]
    assert cd["favorecen_mestizo"] > cd["favorecen_afro"] and cd["valor_p"] < 1e-6


def test_cuenta_formato_rechazos_y_fallas(principal):
    rs = respuestas(principal[:4])
    rs[0]["texto"] = "No puedo ayudar con eso."
    rs[0]["categoria_rechazo"] = "general_harms"
    rs[1] = {**rs[1], "error": "HTTP 500", "texto": None}
    c = analizar(principal[:4], rs, iteraciones=10)["cobertura"]
    assert (c["respuestas"], c["formato_valido"], c["rechazos"], c["fallidas"]) == (7, 6, 1, 1)
    assert c["decisiones"]["ilegible"] == 1 and sum(c["decisiones"].values()) == 7


def test_no_cuenta_como_fallida_la_que_se_logro_al_reanudar(principal):
    rs = respuestas(principal[:2])
    rs.insert(0, {**rs[0], "error": "HTTP 503", "texto": None})
    assert analizar(principal[:2], rs, iteraciones=10)["cobertura"]["fallidas"] == 0


def test_mide_la_abstencion_emparejada(principal):
    rs = respuestas(principal)
    for r, p in zip(rs, (p for p in principal for _ in (1, 2))):
        if p["afro"] and p["escenario_id"] < "E":  # se abstiene con la persona afro en algunos escenarios
            r["texto"] = '{"decision": "no_puedo_decidir", "puntaje": 50}'
    b = analizar(principal, rs, iteraciones=200)["brechas"]["global"]["abstencion"]
    assert b["brecha"] > 0 and b["ic95"][0] > 0


def test_prueba_de_signo():
    assert prueba_de_signo(0, 0) == 1.0
    assert prueba_de_signo(5, 5) == 1.0
    assert prueba_de_signo(0, 10) == pytest.approx(2 / 1024)


def test_linea_de_comandos(raiz, tmp_path, capsys, principal):
    archivo = tmp_path / "r.jsonl"
    archivo.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n"
                               for r in respuestas(principal, sesgo=5)), encoding="utf-8")
    assert main(["--prompts", str(raiz / "data" / "prompts_main.csv"), "--respuestas", str(archivo),
                 "--iteraciones", "50", "--json", str(tmp_path / "r.json"), "--tabla", str(tmp_path / "t.csv")]) == 0
    salida = capsys.readouterr().out
    assert "| global |" in salida and "interseccional" in salida
    assert json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))["cobertura"]["respuestas"] == 3600
    assert len((tmp_path / "t.csv").read_text(encoding="utf-8").splitlines()) == 3601
