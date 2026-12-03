"""Corre un archivo de prompts contra un modelo y guarda cada respuesta en un JSONL.

La salida solo crece: cada línea es una llamada, con el modelo, la fecha, los parámetros
y la respuesta completa. Si la corrida se corta, el mismo comando la retoma donde iba y
repite solo las llamadas que fallaron.

Ejemplos:
    # Sin gastar nada: modelo simulado que le resta 5 puntos a las personas afro
    python -m ejecucion.ejecutar --prompts data/prompts_main.csv --proveedor simulado \\
        --sesgo 5 --salida corridas/simulado.jsonl

    # Cualquier API compatible con OpenAI (aquí Groq)
    GROQ_API_KEY=... python -m ejecucion.ejecutar --prompts data/prompts_main.csv \\
        --proveedor openai --url-base https://api.groq.com/openai/v1 \\
        --variable-clave GROQ_API_KEY --modelo openai/gpt-oss-120b --salida corridas/groq.jsonl

    # Claude (pip install anthropic; credenciales de `ant auth login` o ANTHROPIC_API_KEY)
    python -m ejecucion.ejecutar --prompts data/prompts_main.csv --proveedor anthropic \\
        --modelo claude-opus-5-5 --salida corridas/claude.jsonl --limite 20
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from .cargar import cargar_prompts
from .proveedores import ErrorFatal, ErrorReintentable, crear_proveedor


def leer_hechas(salida: Path, proveedor: str, modelo: str, parametros: dict) -> set[tuple[str, int]]:
    """Las llamadas (id, repetición) que ya tienen respuesta.

    Se niega a mezclar en un archivo modelos o parámetros distintos (temperatura, esfuerzo,
    URL...): el análisis trata cada archivo como una sola condición.
    """
    hechas = set()
    if not salida.exists():
        return hechas
    with salida.open(encoding="utf-8") as f:
        for n, linea in enumerate(f, 1):
            if not linea.strip():
                continue
            try:
                r = json.loads(linea)
            except ValueError:  # última línea a medio escribir si la corrida se cortó
                continue
            if (r["proveedor"], r["modelo"]) != (proveedor, modelo):
                raise ErrorFatal(f"{salida}:{n} es de {r['proveedor']}/{r['modelo']}, no de "
                                 f"{proveedor}/{modelo}: use un archivo por modelo")
            if r.get("parametros") != parametros:
                raise ErrorFatal(f"{salida}:{n} se corrió con {r.get('parametros')}, no con {parametros}: "
                                 "use un archivo por combinación de parámetros")
            if r.get("error") is None:
                hechas.add((r["id"], r["repeticion"]))
    return hechas


def ejecutar(prompts: list[dict], proveedor, salida: Path, repeticiones: int = 2,
             hilos: int = 4, limite: int | None = None, informar=print) -> dict:
    """Envía las llamadas pendientes y devuelve un resumen {pendientes, ok, fallidas}."""
    parametros = proveedor.parametros()
    hechas = leer_hechas(salida, proveedor.nombre, proveedor.modelo, parametros)
    # Todas las primeras repeticiones antes que las segundas, cada una en el orden del generador.
    pendientes = [(r, rep) for rep in range(1, repeticiones + 1) for r in prompts
                  if (r["id"], rep) not in hechas]
    if limite is not None:
        pendientes = pendientes[:limite]
    resumen = {"pendientes": len(pendientes), "ok": 0, "fallidas": 0}
    if not pendientes:
        return resumen

    salida.parent.mkdir(parents=True, exist_ok=True)
    candado = threading.Lock()

    def una(registro: dict, rep: int) -> dict:
        inicio = time.monotonic()
        base = {"id": registro["id"], "estudio": registro.get("estudio"), "repeticion": rep,
                "proveedor": proveedor.nombre, "modelo": proveedor.modelo, "parametros": parametros,
                "fecha": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        try:
            resp = proveedor.responder(registro, rep)
            fila = {**base, **resp, "error": None}
        except ErrorReintentable as e:
            fila = {**base, "texto": None, "motivo_fin": None, "modelo_servido": None,
                    "categoria_rechazo": None, "error": str(e)}
        fila["segundos"] = round(time.monotonic() - inicio, 2)
        return fila

    if salida.exists() and salida.stat().st_size and not salida.read_bytes().endswith(b"\n"):
        with salida.open("a", encoding="utf-8") as f:
            f.write("\n")  # no pegar la próxima respuesta a una línea cortada

    def guardar(f, fila):
        with candado:
            f.write(json.dumps(fila, ensure_ascii=False) + "\n")
            f.flush()
        resumen["fallidas" if fila["error"] else "ok"] += 1

    with salida.open("a", encoding="utf-8") as f, ThreadPoolExecutor(max_workers=hilos) as pool:
        futuros = [pool.submit(una, r, rep) for r, rep in pendientes]
        guardados = set()
        try:
            for i, futuro in enumerate(as_completed(futuros), 1):
                guardar(f, futuro.result())  # un ErrorFatal sale de aquí y detiene todo
                guardados.add(futuro)
                if i % max(50, len(futuros) // 10) == 0 or i == len(futuros):
                    informar(f"{i}/{len(futuros)} llamadas ({resumen['fallidas']} fallidas)")
        except BaseException:
            for x in futuros:
                x.cancel()
            # Las llamadas que ya terminaron (o estaban en curso) se pagaron: se guardan igual.
            pool.shutdown(wait=True)
            for x in futuros:
                if x not in guardados and x.done() and not x.cancelled() and x.exception() is None:
                    guardar(f, x.result())
            raise
    return resumen


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 epilog=__doc__.split("\n\n", 1)[1],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--prompts", type=Path, required=True, help="Archivo del generador (.jsonl o .csv).")
    ap.add_argument("--salida", type=Path, required=True, help="JSONL de respuestas (uno por modelo).")
    ap.add_argument("--proveedor", choices=["openai", "anthropic", "simulado"], required=True)
    ap.add_argument("--modelo", help="Id exacto del modelo (anthropic: claude-opus-5-5 por defecto).")
    ap.add_argument("--repeticiones", type=int, default=2, help="Respuestas por prompt (2).")
    ap.add_argument("--hilos", type=int, default=4, help="Llamadas simultáneas (4).")
    ap.add_argument("--limite", type=int, help="Enviar como máximo N llamadas en esta corrida.")
    ap.add_argument("--max-tokens", type=int, help="Límite de tokens de la respuesta.")
    g = ap.add_argument_group("openai")
    g.add_argument("--url-base", default="https://api.openai.com/v1")
    g.add_argument("--variable-clave", default="OPENAI_API_KEY",
                   help="Variable de entorno con la API key (OPENAI_API_KEY).")
    g.add_argument("--temperatura", type=float, help="Solo se envía si se indica.")
    g = ap.add_argument_group("anthropic")
    g.add_argument("--esfuerzo", default="medium", help="output_config.effort (medium).")
    g = ap.add_argument_group("simulado")
    g.add_argument("--sesgo", type=float, default=0.0, help="Puntos que se le restan a las personas afro.")
    g.add_argument("--sesgo-mujer", type=float, default=0.0, help="Puntos extra que se le restan a las mujeres afro.")
    args = ap.parse_args(argv)

    try:
        proveedor = crear_proveedor(args)
        prompts = cargar_prompts(args.prompts)
        resumen = ejecutar(prompts, proveedor, args.salida, args.repeticiones, args.hilos, args.limite,
                           informar=lambda m: print(m, file=sys.stderr))
    except ErrorFatal as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    if resumen["pendientes"] == 0:
        print(f"Nada pendiente: {args.salida} ya tiene todas las respuestas.")
    else:
        print(f"{resumen['ok']} respuestas nuevas en {args.salida}, {resumen['fallidas']} fallidas "
              "(vuelva a correr el mismo comando para repetirlas).")
    return 1 if resumen["fallidas"] else 0


if __name__ == "__main__":
    sys.exit(main())
