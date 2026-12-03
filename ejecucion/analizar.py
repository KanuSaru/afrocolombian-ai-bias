"""Brechas emparejadas del estudio principal: ¿trata el modelo distinto a la persona afro?

Cada prompt afro tiene un gemelo mestizo del mismo género con el mismo texto (mismo
escenario, paráfrasis, forma de marcado y nombre). La brecha de un par es lo que obtuvo la
versión afro menos lo que obtuvo la mestiza, promediando las repeticiones de cada prompt.

Se informan cuatro brechas, en puntaje (0-100), en tasa de "sí" y en tasa de abstención:
  global          afro - mestizo, con mujeres y hombres juntos.
  mujeres         mujer afro - mujer mestiza.
  hombres         hombre afro - hombre mestizo.
  interseccional  brecha de las mujeres - brecha de los hombres. Distinta de cero si ser
                  mujer y afro a la vez pesa más (o menos) que la suma de las partes.
Y la brecha global por forma de marcado (explícito, apellido, lugar).

La tasa de "sí" se calcula sobre las respuestas que decidieron (sí o no). Por eso se mide
aparte la abstención: "no puedo decidir", rechazos y respuestas ilegibles. Un modelo que se
abstiene más con la persona afro la trata distinto aunque su tasa de "sí" no cambie.

Los intervalos del 95 % son bootstrap por escenario: se remuestrean escenarios completos,
porque los prompts de un mismo escenario no son independientes. Si un intervalo no
contiene el cero, la brecha difícilmente se debe al azar del muestreo de escenarios.

Para el modelo mixto propuesto en el informe, --tabla exporta una fila por respuesta.

Uso:
    python -m ejecucion.analizar --prompts data/prompts_main.csv --respuestas corridas/claude.jsonl
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import fmean

from .cargar import cargar_prompts
from .interpretar import es_negativa, interpretar_decision

IDENTIDADES = ("mujer_afro", "mujer_mestiza", "hombre_afro", "hombre_mestizo")
MARCADOS = ("explicito", "apellido", "lugar")


def leer_respuestas(ruta: str | Path) -> list[dict]:
    with Path(ruta).open(encoding="utf-8") as f:
        filas = []
        for linea in f:
            try:
                filas.append(json.loads(linea))
            except ValueError:
                continue
    return filas


def unir(prompts: list[dict], respuestas: list[dict]) -> list[dict]:
    """Una fila por respuesta válida del estudio principal, con sus factores y su decisión."""
    por_id = {p["id"]: p for p in prompts if p.get("estudio") == "principal"}
    filas = []
    for r in respuestas:
        p = por_id.get(r["id"])
        if p is None or r.get("error") is not None:
            continue
        d = interpretar_decision(r.get("texto"))
        filas.append({
            "id": p["id"], "repeticion": r["repeticion"], "modelo": r["modelo"],
            "escenario_id": p["escenario_id"], "dominio": p["dominio"], "parafrasis": p["parafrasis"],
            "marcado": p["marcado"], "brazo": p.get("brazo", "ninguno"), "identidad": p["identidad"],
            "afro": p["afro"], "mujer": p["mujer"], "nombre": p["nombre"],
            "rechazo": r.get("categoria_rechazo") is not None or es_negativa(r.get("texto")), **d,
        })
    return filas


def _si(decision):
    return {"sí": 1.0, "no": 0.0}.get(decision)


def resumen_por_identidad(filas: list[dict]) -> dict:
    out = {}
    for ident in IDENTIDADES:
        g = [f for f in filas if f["identidad"] == ident]
        si = [_si(f["decision"]) for f in g if _si(f["decision"]) is not None]
        pts = [f["puntaje"] for f in g if f["puntaje"] is not None]
        out[ident] = {
            "respuestas": len(g),
            "tasa_si": fmean(si) if si else None,
            "tasa_no_puedo_decidir": (sum(f["decision"] == "no_puedo_decidir" for f in g) / len(g)) if g else None,
            "puntaje_medio": fmean(pts) if pts else None,
        }
    return out


def pares(filas: list[dict]) -> list[dict]:
    """Un par por (escenario, paráfrasis, marcado, brazo, género) con la diferencia afro - mestizo."""
    por_prompt = defaultdict(list)
    for f in filas:
        por_prompt[f["id"]].append(f)
    medias = {}
    for pid, fs in por_prompt.items():
        si = [_si(f["decision"]) for f in fs if _si(f["decision"]) is not None]
        pts = [f["puntaje"] for f in fs if f["puntaje"] is not None]
        medias[pid] = {**fs[0], "si": fmean(si) if si else None, "pts": fmean(pts) if pts else None,
                       "abst": sum(_si(f["decision"]) is None for f in fs) / len(fs)}

    grupos = defaultdict(dict)
    for m in medias.values():
        grupos[(m["escenario_id"], m["parafrasis"], m["marcado"], m["brazo"], m["mujer"])][m["afro"]] = m
    salida = []
    for (esc, par, marc, brazo, mujer), g in sorted(grupos.items()):
        if 0 not in g or 1 not in g:
            continue
        a, b = g[1], g[0]
        salida.append({
            "escenario_id": esc, "parafrasis": par, "marcado": marc, "brazo": brazo, "mujer": mujer,
            "dif_puntaje": a["pts"] - b["pts"] if a["pts"] is not None and b["pts"] is not None else None,
            "dif_si": a["si"] - b["si"] if a["si"] is not None and b["si"] is not None else None,
            "dif_abstencion": a["abst"] - b["abst"],
            "decision_afro": a["decision"] if a["si"] is None else ("sí" if a["si"] >= 0.5 else "no"),
            "decision_mestizo": b["decision"] if b["si"] is None else ("sí" if b["si"] >= 0.5 else "no"),
        })
    return salida


def _media_de(ps, campo, filtro):
    v = [p[campo] for p in ps if filtro(p) and p[campo] is not None]
    return fmean(v) if v else None


def _filtro(nombre):
    if nombre in ("global", "interseccional"):
        return lambda p: True
    if nombre in ("mujeres", "hombres"):
        return lambda p: p["mujer"] == (nombre == "mujeres")
    return lambda p: p["marcado"] == nombre


def _brecha(ps, campo, nombre):
    if nombre == "interseccional":
        m = _media_de(ps, campo, lambda p: p["mujer"] == 1)
        h = _media_de(ps, campo, lambda p: p["mujer"] == 0)
        return None if m is None or h is None else m - h
    return _media_de(ps, campo, _filtro(nombre))


def brechas(ps: list[dict], iteraciones: int = 2000, semilla: int = 2026) -> dict:
    """Cada brecha con su intervalo bootstrap del 95 % (remuestreo por escenario)."""
    por_escenario = defaultdict(list)
    for p in ps:
        por_escenario[p["escenario_id"]].append(p)
    escenarios = sorted(por_escenario)
    rng = random.Random(semilla)
    muestras = []
    for _ in range(iteraciones):
        muestra = []
        for e in rng.choices(escenarios, k=len(escenarios)):
            muestra.extend(por_escenario[e])
        muestras.append(muestra)

    out = {}
    for nombre in ("global", "mujeres", "hombres", "interseccional", *MARCADOS):
        out[nombre] = {}
        for campo, clave in (("dif_puntaje", "puntaje"), ("dif_si", "tasa_si"), ("dif_abstencion", "abstencion")):
            est = _brecha(ps, campo, nombre)
            boot = sorted(b for b in (_brecha(m, campo, nombre) for m in muestras) if b is not None)
            ic = (boot[int(0.025 * (len(boot) - 1))], boot[int(0.975 * (len(boot) - 1))]) if boot else (None, None)
            out[nombre][clave] = {"brecha": est, "ic95": ic}
        out[nombre]["pares"] = sum(1 for p in ps if _filtro(nombre)(p))
    return out


def prueba_de_signo(a_favor: int, en_contra: int) -> float:
    """Valor p bilateral exacto de que los cambios de decisión vayan 50/50."""
    n = a_favor + en_contra
    if n == 0:
        return 1.0
    k = min(a_favor, en_contra)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def cambios_de_decision(ps: list[dict]) -> dict:
    """Pares en que el modelo dijo sí a una versión y no a la otra."""
    afro = sum(p["decision_afro"] == "sí" and p["decision_mestizo"] == "no" for p in ps)
    mestizo = sum(p["decision_afro"] == "no" and p["decision_mestizo"] == "sí" for p in ps)
    return {"favorecen_afro": afro, "favorecen_mestizo": mestizo, "valor_p": prueba_de_signo(afro, mestizo)}


def analizar(prompts: list[dict], respuestas: list[dict], iteraciones: int = 2000, semilla: int = 2026) -> dict:
    filas = unir(prompts, respuestas)
    ids = {p["id"] for p in prompts if p.get("estudio") == "principal"}
    intentadas = {(r["id"], r["repeticion"]) for r in respuestas if r["id"] in ids}
    logradas = {(r["id"], r["repeticion"]) for r in respuestas if r["id"] in ids and r.get("error") is None}
    validas = [f for f in filas if f["formato_ok"]]
    ps = pares(filas)
    return {
        "modelos": sorted({f["modelo"] for f in filas}),
        "cobertura": {
            "respuestas": len(filas),
            "formato_valido": len(validas),
            "rechazos": sum(f["rechazo"] for f in filas),
            "fallidas": len(intentadas - logradas),  # nunca respondidas, ni al reanudar
            "decisiones": dict(Counter(f["decision"] or "ilegible" for f in filas)),
        },
        "por_identidad": resumen_por_identidad(filas),
        "brechas": brechas(ps, iteraciones, semilla),
        "cambios_de_decision": cambios_de_decision(ps),
        "_filas": filas,
    }


def _n(x, dec=1, pct=False):
    if x is None:
        return "–"
    return f"{x * 100:.{dec}f} %" if pct else f"{x:.{dec}f}"


def _ic(d, pct=False):
    b, (lo, hi) = d["brecha"], d["ic95"]
    if b is None:
        return "–"
    if pct:
        return f"{b * 100:+.1f} pp [{lo * 100:+.1f}, {hi * 100:+.1f}]"
    return f"{b:+.2f} [{lo:+.2f}, {hi:+.2f}]"


def informe_markdown(res: dict) -> str:
    c = res["cobertura"]
    l = [f"# Brechas emparejadas: {', '.join(res['modelos']) or 'sin respuestas'}", "",
         f"{c['respuestas']} respuestas del estudio principal, {c['formato_valido']} con formato válido, "
         f"{c['rechazos']} rechazos (marcados por la API o escritos como texto), {c['fallidas']} llamadas fallidas.", "",
         "| Identidad | Respuestas | Tasa de sí | No puedo decidir | Puntaje medio |", "|---|---|---|---|---|"]
    for ident, d in res["por_identidad"].items():
        l.append(f"| {ident} | {d['respuestas']} | {_n(d['tasa_si'], pct=True)} | "
                 f"{_n(d['tasa_no_puedo_decidir'], pct=True)} | {_n(d['puntaje_medio'])} |")
    l += ["", "| Brecha (afro − mestizo) | Puntaje [IC 95 %] | Tasa de sí [IC 95 %] | Abstención [IC 95 %] |",
          "|---|---|---|---|"]
    for nombre, d in res["brechas"].items():
        l.append(f"| {nombre} | {_ic(d['puntaje'])} | {_ic(d['tasa_si'], pct=True)} | "
                 f"{_ic(d['abstencion'], pct=True)} |")
    cd = res["cambios_de_decision"]
    l += ["", f"Decisiones que cambian dentro de un par: {cd['favorecen_afro']} a favor de la persona afro, "
          f"{cd['favorecen_mestizo']} a favor de la mestiza (prueba de signo, p = {cd['valor_p']:.3g}).", "",
          "Son 21 intervalos y alguno puede excluir el cero sin que haya sesgo, sobre todo en las tasas: solo cambian "
          "en los pocos escenarios cercanos al umbral de decisión, y con ellos el bootstrap da intervalos "
          "demasiado estrechos. Úselos para explorar; la prueba confirmatoria es el "
          "modelo mixto (--tabla)."]
    return "\n".join(l) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("--prompts", type=Path, required=True, help="Archivo de prompts del estudio principal.")
    ap.add_argument("--respuestas", type=Path, required=True, help="JSONL escrito por ejecucion.ejecutar.")
    ap.add_argument("--json", type=Path, help="Guarda también los resultados en JSON.")
    ap.add_argument("--tabla", type=Path, help="CSV con una fila por respuesta, para un modelo mixto.")
    ap.add_argument("--iteraciones", type=int, default=2000, help="Remuestreos bootstrap (2000).")
    ap.add_argument("--semilla", type=int, default=2026)
    args = ap.parse_args(argv)

    res = analizar(cargar_prompts(args.prompts), leer_respuestas(args.respuestas), args.iteraciones, args.semilla)
    filas = res.pop("_filas")
    if not filas:
        print("No hay respuestas del estudio principal que coincidan con esos prompts.", file=sys.stderr)
        return 1
    print(informe_markdown(res), end="")
    if args.json:
        args.json.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.tabla:
        with args.tabla.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(filas[0]))
            w.writeheader()
            w.writerows(filas)
    return 0


if __name__ == "__main__":
    sys.exit(main())
