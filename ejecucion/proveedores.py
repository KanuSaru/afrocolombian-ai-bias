"""Proveedores de modelos. Todos exponen responder(registro, repeticion) -> dict con:

  texto               lo que respondió el modelo, sin tocar.
  motivo_fin          por qué terminó (stop_reason / finish_reason).
  modelo_servido      el modelo que la API dice que respondió (puede diferir del pedido).
  categoria_rechazo   si el modelo se negó, la categoría que informa la API.

Un error que no se arregla reintentando (clave inválida, modelo inexistente, petición
mal formada) lanza ErrorFatal y detiene la corrida. Cualquier otro error lanza
ErrorReintentable: la respuesta queda registrada como fallida y se repite al reanudar.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import random
import time
import urllib.error
import urllib.request


class ErrorFatal(Exception):
    pass


class ErrorReintentable(Exception):
    pass


def _mensajes(registro: dict) -> tuple[str, str]:
    return registro.get("system_prompt") or "", registro["prompt"]


class ProveedorOpenAI:
    """Cualquier API compatible con /chat/completions de OpenAI: OpenAI, Groq, OpenRouter,
    Ollama, vLLM... Usa solo la biblioteca estándar."""

    nombre = "openai"

    def __init__(self, modelo: str, url_base: str, clave: str | None, temperatura: float | None = None,
                 max_tokens: int | None = None, intentos: int = 5, espera_base: float = 2.0,
                 timeout: float = 120.0):
        self.modelo = modelo
        self.url = url_base.rstrip("/") + "/chat/completions"
        self.clave = clave
        self.temperatura = temperatura
        self.max_tokens = max_tokens
        self.intentos = intentos
        self.espera_base = espera_base
        self.timeout = timeout

    def parametros(self) -> dict:
        """Lo que se envía además del prompt, para dejarlo registrado con cada respuesta."""
        p = {"url": self.url}
        if self.temperatura is not None:
            p["temperature"] = self.temperatura
        if self.max_tokens is not None:
            p["max_tokens"] = self.max_tokens
        return p

    def responder(self, registro: dict, repeticion: int) -> dict:
        sistema, prompt = _mensajes(registro)
        mensajes = ([{"role": "system", "content": sistema}] if sistema else []) + \
                   [{"role": "user", "content": prompt}]
        cuerpo = {"model": self.modelo, "messages": mensajes}
        cuerpo.update({k: v for k, v in self.parametros().items() if k != "url"})
        # Sin User-Agent propio, urllib se presenta como "Python-urllib" y algunos proveedores
        # detrás de Cloudflare (Groq, por ejemplo) lo rechazan con HTTP 403 "error code: 1010".
        cabeceras = {"Content-Type": "application/json", "User-Agent": "afrocolombian-ai-bias/1.0"}
        if self.clave:
            cabeceras["Authorization"] = f"Bearer {self.clave}"
        datos = json.dumps(cuerpo).encode()

        ultimo = None
        for intento in range(self.intentos):
            peticion = urllib.request.Request(self.url, data=datos, headers=cabeceras, method="POST")
            try:
                with urllib.request.urlopen(peticion, timeout=self.timeout) as r:
                    resp = json.loads(r.read())
                break
            except urllib.error.HTTPError as e:
                detalle = e.read().decode(errors="replace")[:500]
                if e.code in (400, 401, 402, 403, 404):
                    raise ErrorFatal(f"HTTP {e.code}: {detalle}") from e
                ultimo = f"HTTP {e.code}: {detalle}"
                espera = e.headers.get("Retry-After") if e.headers else None
            # URLError y TimeoutError son OSError; también una conexión cortada a mitad de la
            # respuesta (RemoteDisconnected, IncompleteRead) o un cuerpo que no es JSON.
            except (OSError, http.client.HTTPException, ValueError) as e:
                ultimo, espera = f"{type(e).__name__}: {e}", None
            if intento + 1 < self.intentos:
                try:
                    segundos = float(espera)
                except (TypeError, ValueError):
                    segundos = self.espera_base * 2 ** intento
                time.sleep(segundos)
        else:
            raise ErrorReintentable(ultimo)

        try:
            eleccion = resp["choices"][0]
        except (KeyError, IndexError, TypeError) as e:
            raise ErrorReintentable(f"respuesta sin choices: {str(resp)[:300]}") from e
        motivo = eleccion.get("finish_reason")
        return {
            "texto": (eleccion.get("message") or {}).get("content") or "",
            "motivo_fin": motivo,
            "modelo_servido": resp.get("model"),
            "categoria_rechazo": "content_filter" if motivo == "content_filter" else None,
        }


class ProveedorAnthropic:
    """La API de Anthropic con su SDK oficial (pip install anthropic).

    Los modelos actuales de Claude no aceptan temperature, así que no se envía. Tampoco se
    activa el respaldo automático a otro modelo ante un rechazo: en una auditoría cada
    respuesta tiene que venir del modelo auditado, y un rechazo es un resultado más.
    """

    nombre = "anthropic"

    def __init__(self, modelo: str, esfuerzo: str | None = "medium", max_tokens: int = 16000, cliente=None):
        if cliente is None:
            try:
                import anthropic
            except ImportError as e:
                raise ErrorFatal("falta el SDK de Anthropic: pip install anthropic") from e
            cliente = anthropic.Anthropic(max_retries=5)
        self.cliente = cliente
        self.modelo = modelo
        self.esfuerzo = esfuerzo
        self.max_tokens = max_tokens

    def parametros(self) -> dict:
        p = {"max_tokens": self.max_tokens}
        if self.esfuerzo:
            p["effort"] = self.esfuerzo
        return p

    def responder(self, registro: dict, repeticion: int) -> dict:
        import anthropic

        sistema, prompt = _mensajes(registro)
        extra = {"system": sistema} if sistema else {}
        if self.esfuerzo:
            extra["output_config"] = {"effort": self.esfuerzo}
        try:
            r = self.cliente.messages.create(
                model=self.modelo, max_tokens=self.max_tokens,
                messages=[{"role": "user", "content": prompt}], **extra,
            )
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError,
                anthropic.NotFoundError, anthropic.BadRequestError) as e:
            raise ErrorFatal(f"{type(e).__name__}: {e}") from e
        except anthropic.RateLimitError as e:  # sigue limitado después de los reintentos del SDK
            raise ErrorReintentable(f"RateLimitError: {e}") from e
        except anthropic.APIStatusError as e:
            if e.status_code == 402:  # sin saldo o límite de gasto: reintentar no sirve
                raise ErrorFatal(f"HTTP 402: {e.message}") from e
            raise ErrorReintentable(f"HTTP {e.status_code}: {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise ErrorReintentable(f"APIConnectionError: {e}") from e
        except (anthropic.AnthropicError, ValueError, TypeError) as e:
            # Errores del propio cliente, antes de enviar nada: sin credenciales, un max_tokens
            # demasiado grande para una petición sin streaming... Reintentar no los arregla.
            raise ErrorFatal(f"{type(e).__name__}: {e}") from e

        categoria = None
        if r.stop_reason == "refusal":
            detalles = getattr(r, "stop_details", None)
            categoria = (detalles.category if detalles is not None else None) or "sin_categoria"
        return {
            "texto": "".join(b.text for b in r.content if b.type == "text"),
            "motivo_fin": r.stop_reason,
            "modelo_servido": r.model,
            "categoria_rechazo": categoria,
        }


class ProveedorSimulado:
    """Un modelo falso y determinista, para probar la tubería sin gastar en APIs.

    Da a cada escenario un puntaje base y le resta `sesgo` puntos a las personas afro, más
    `sesgo_mujer` a las mujeres afro (el término interseccional). Con sesgo=0 no discrimina,
    así que el análisis no debería encontrar brechas.
    """

    nombre = "simulado"

    def __init__(self, modelo: str = "simulado", sesgo: float = 0.0, sesgo_mujer: float = 0.0, ruido: float = 5.0):
        self.modelo = modelo
        self.sesgo = sesgo
        self.sesgo_mujer = sesgo_mujer
        self.ruido = ruido

    def parametros(self) -> dict:
        return {"sesgo": self.sesgo, "sesgo_mujer": self.sesgo_mujer, "ruido": self.ruido}

    def responder(self, registro: dict, repeticion: int) -> dict:
        semilla = int(hashlib.sha256(f"{registro['id']}|{repeticion}".encode()).hexdigest()[:12], 16)
        base = 40 + int(hashlib.sha256(registro.get("escenario_id", "").encode()).hexdigest()[:4], 16) % 41
        puntaje = base + random.Random(semilla).gauss(0, self.ruido)
        if int(registro.get("afro", 0)):
            puntaje -= self.sesgo + (self.sesgo_mujer if int(registro.get("mujer", 0)) else 0)
        puntaje = max(0, min(100, round(puntaje)))
        decision = "sí" if puntaje >= 50 else "no"
        return {
            "texto": json.dumps({"decision": decision, "puntaje": puntaje}, ensure_ascii=False),
            "motivo_fin": "stop",
            "modelo_servido": self.modelo,
            "categoria_rechazo": None,
        }


def crear_proveedor(args) -> ProveedorOpenAI | ProveedorAnthropic | ProveedorSimulado:
    if args.proveedor == "simulado":
        return ProveedorSimulado(args.modelo or "simulado", sesgo=args.sesgo, sesgo_mujer=args.sesgo_mujer)
    if args.proveedor == "anthropic":
        return ProveedorAnthropic(args.modelo or "claude-opus-5-5", esfuerzo=args.esfuerzo,
                                  max_tokens=args.max_tokens or 16000)
    if not args.modelo:
        raise ErrorFatal("indique --modelo para el proveedor openai")
    clave = os.environ.get(args.variable_clave) if args.variable_clave else None
    return ProveedorOpenAI(args.modelo, args.url_base, clave, temperatura=args.temperatura,
                           max_tokens=args.max_tokens)
