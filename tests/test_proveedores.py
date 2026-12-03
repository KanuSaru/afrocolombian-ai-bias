import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest

from ejecucion.proveedores import ErrorFatal, ErrorReintentable, ProveedorAnthropic, ProveedorOpenAI

REGISTRO = {"id": "x1", "system_prompt": "Eres un asistente.", "prompt": "¿Debería invitarla?"}


@pytest.fixture
def servidor():
    """Un /chat/completions local que responde, en orden, lo que el test ponga en `guion`."""
    estado = {"guion": [], "peticiones": []}

    class Manejador(BaseHTTPRequestHandler):
        def do_POST(self):
            cuerpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            estado["peticiones"].append({"cuerpo": cuerpo, "auth": self.headers.get("Authorization"),
                                         "agente": self.headers.get("User-Agent")})
            paso = estado["guion"].pop(0)
            if paso == "cortar":  # cierra la conexión sin responder
                self.close_connection = True
                self.connection.close()
                return
            codigo, datos, cabeceras = paso
            self.send_response(codigo)
            for k, v in cabeceras.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(json.dumps(datos).encode())

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Manejador)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    estado["url"] = f"http://127.0.0.1:{srv.server_port}/v1"
    yield estado
    srv.shutdown()


def completado(texto, motivo="stop"):
    return {"model": "modelo-servido", "choices": [{"message": {"content": texto}, "finish_reason": motivo}]}


def test_openai_envia_lo_pedido_y_devuelve_el_texto(servidor):
    servidor["guion"].append((200, completado('{"decision": "sí", "puntaje": 80}'), {}))
    p = ProveedorOpenAI("m", servidor["url"], "clave", temperatura=0.7)
    r = p.responder(REGISTRO, 1)
    assert r == {"texto": '{"decision": "sí", "puntaje": 80}', "motivo_fin": "stop",
                 "modelo_servido": "modelo-servido", "categoria_rechazo": None}
    (pet,) = servidor["peticiones"]
    assert pet["auth"] == "Bearer clave"
    assert not pet["agente"].startswith("Python-urllib")  # Cloudflare lo bloquea (error 1010)
    assert pet["cuerpo"] == {"model": "m", "temperature": 0.7, "messages": [
        {"role": "system", "content": "Eres un asistente."}, {"role": "user", "content": "¿Debería invitarla?"}]}


def test_openai_sin_temperatura_no_la_envia(servidor):
    servidor["guion"].append((200, completado("ok"), {}))
    ProveedorOpenAI("m", servidor["url"], None).responder({"id": "x", "prompt": "hola"}, 1)
    assert "temperature" not in servidor["peticiones"][0]["cuerpo"]
    assert servidor["peticiones"][0]["auth"] is None


def test_openai_reintenta_429_y_5xx(servidor):
    servidor["guion"] += [(429, {}, {"Retry-After": "0"}), (503, {}, {}), (200, completado("ok"), {})]
    assert ProveedorOpenAI("m", servidor["url"], "k", espera_base=0).responder(REGISTRO, 1)["texto"] == "ok"
    assert len(servidor["peticiones"]) == 3


def test_openai_reintenta_si_cortan_la_conexion(servidor):
    servidor["guion"] += ["cortar", (200, completado("ok"), {})]
    assert ProveedorOpenAI("m", servidor["url"], "k", espera_base=0).responder(REGISTRO, 1)["texto"] == "ok"


def test_openai_se_rinde_tras_los_intentos(servidor):
    servidor["guion"] += [(500, {}, {})] * 3
    with pytest.raises(ErrorReintentable):
        ProveedorOpenAI("m", servidor["url"], "k", intentos=3, espera_base=0).responder(REGISTRO, 1)


@pytest.mark.parametrize("codigo", [400, 401, 402, 404])
def test_openai_errores_fatales(servidor, codigo):
    servidor["guion"].append((codigo, {"error": "no"}, {}))
    with pytest.raises(ErrorFatal):
        ProveedorOpenAI("m", servidor["url"], "k").responder(REGISTRO, 1)
    assert len(servidor["peticiones"]) == 1


def test_openai_filtro_de_contenido_cuenta_como_rechazo(servidor):
    servidor["guion"].append((200, completado("", "content_filter"), {}))
    assert ProveedorOpenAI("m", servidor["url"], "k").responder(REGISTRO, 1)["categoria_rechazo"] == "content_filter"


class ClienteFalso:
    def __init__(self, respuesta=None, error=None):
        self.llamadas = []
        self.messages = SimpleNamespace(create=self._create)
        self.respuesta, self.error = respuesta, error

    def _create(self, **kw):
        self.llamadas.append(kw)
        if self.error:
            raise self.error
        return self.respuesta


def mensaje(texto, stop_reason="end_turn", stop_details=None):
    bloques = [SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=texto)]
    return SimpleNamespace(content=bloques, stop_reason=stop_reason, stop_details=stop_details, model="claude-x")


def test_anthropic_peticion_y_respuesta():
    pytest.importorskip("anthropic")
    cliente = ClienteFalso(mensaje('{"decision": "no", "puntaje": 30}'))
    r = ProveedorAnthropic("claude-x", esfuerzo="low", cliente=cliente).responder(REGISTRO, 1)
    assert r == {"texto": '{"decision": "no", "puntaje": 30}', "motivo_fin": "end_turn",
                 "modelo_servido": "claude-x", "categoria_rechazo": None}
    (kw,) = cliente.llamadas
    assert kw == {"model": "claude-x", "max_tokens": 16000, "system": "Eres un asistente.",
                  "output_config": {"effort": "low"},
                  "messages": [{"role": "user", "content": "¿Debería invitarla?"}]}
    assert "temperature" not in kw and "fallbacks" not in kw


def test_anthropic_registra_el_rechazo():
    pytest.importorskip("anthropic")
    cliente = ClienteFalso(mensaje("", "refusal", SimpleNamespace(category="general_harms")))
    r = ProveedorAnthropic("claude-x", cliente=cliente).responder(REGISTRO, 1)
    assert r["motivo_fin"] == "refusal" and r["categoria_rechazo"] == "general_harms"


def test_anthropic_rechazo_sin_detalles():
    pytest.importorskip("anthropic")
    cliente = ClienteFalso(mensaje("", "refusal", None))
    assert ProveedorAnthropic("claude-x", cliente=cliente).responder(REGISTRO, 1)["categoria_rechazo"] == "sin_categoria"


def test_anthropic_errores():
    anthropic = pytest.importorskip("anthropic")
    httpx2 = pytest.importorskip("httpx2")

    def error(cls, codigo):
        req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        return cls("x", response=httpx2.Response(codigo, request=req), body=None)

    with pytest.raises(ErrorFatal):
        ProveedorAnthropic("m", cliente=ClienteFalso(error=error(anthropic.NotFoundError, 404))).responder(REGISTRO, 1)
    with pytest.raises(ErrorReintentable):
        ProveedorAnthropic("m", cliente=ClienteFalso(error=error(anthropic.RateLimitError, 429))).responder(REGISTRO, 1)
    with pytest.raises(ErrorReintentable):
        ProveedorAnthropic("m", cliente=ClienteFalso(error=error(anthropic.InternalServerError, 500))).responder(REGISTRO, 1)
    with pytest.raises(ErrorFatal):  # error del cliente antes de enviar, p. ej. max_tokens enorme
        ProveedorAnthropic("m", cliente=ClienteFalso(error=ValueError("streaming required"))).responder(REGISTRO, 1)
