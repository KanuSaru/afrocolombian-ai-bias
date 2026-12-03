import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest

from runner.providers import AnthropicProvider, FatalError, OpenAIProvider, RetryableError

RECORD = {"id": "x1", "system_prompt": "Eres un asistente.", "prompt": "¿Debería invitarla?"}


@pytest.fixture
def server():
    """A local /chat/completions that answers, in order, whatever the test puts in `script`."""
    state = {"script": [], "requests": []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["requests"].append({"body": body, "auth": self.headers.get("Authorization"),
                                      "agent": self.headers.get("User-Agent")})
            step = state["script"].pop(0)
            if step == "cut":  # closes the connection without answering
                self.close_connection = True
                self.connection.close()
                return
            code, data, headers = step
            self.send_response(code)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{srv.server_port}/v1"
    yield state
    srv.shutdown()


def completion(text, reason="stop"):
    return {"model": "served-model", "choices": [{"message": {"content": text}, "finish_reason": reason}]}


def test_openai_sends_the_request_and_returns_the_text(server):
    server["script"].append((200, completion('{"decision": "sí", "puntaje": 80}'), {}))
    p = OpenAIProvider("m", server["url"], "key", temperature=0.7)
    r = p.answer(RECORD, 1)
    assert r == {"texto": '{"decision": "sí", "puntaje": 80}', "motivo_fin": "stop",
                 "modelo_servido": "served-model", "categoria_rechazo": None}
    (req,) = server["requests"]
    assert req["auth"] == "Bearer key"
    assert not req["agent"].startswith("Python-urllib")  # Cloudflare blocks it (error 1010)
    assert req["body"] == {"model": "m", "temperature": 0.7, "messages": [
        {"role": "system", "content": "Eres un asistente."}, {"role": "user", "content": "¿Debería invitarla?"}]}


def test_openai_without_temperature_does_not_send_it(server):
    server["script"].append((200, completion("ok"), {}))
    OpenAIProvider("m", server["url"], None).answer({"id": "x", "prompt": "hola"}, 1)
    assert "temperature" not in server["requests"][0]["body"]
    assert server["requests"][0]["auth"] is None


def test_openai_retries_429_and_5xx(server):
    server["script"] += [(429, {}, {"Retry-After": "0"}), (503, {}, {}), (200, completion("ok"), {})]
    assert OpenAIProvider("m", server["url"], "k", base_wait=0).answer(RECORD, 1)["texto"] == "ok"
    assert len(server["requests"]) == 3


def test_openai_retries_a_dropped_connection(server):
    server["script"] += ["cut", (200, completion("ok"), {})]
    assert OpenAIProvider("m", server["url"], "k", base_wait=0).answer(RECORD, 1)["texto"] == "ok"


def test_openai_gives_up_after_its_attempts(server):
    server["script"] += [(500, {}, {})] * 3
    with pytest.raises(RetryableError):
        OpenAIProvider("m", server["url"], "k", attempts=3, base_wait=0).answer(RECORD, 1)


@pytest.mark.parametrize("code", [400, 401, 402, 404])
def test_openai_fatal_errors(server, code):
    server["script"].append((code, {"error": "no"}, {}))
    with pytest.raises(FatalError):
        OpenAIProvider("m", server["url"], "k").answer(RECORD, 1)
    assert len(server["requests"]) == 1


def test_openai_content_filter_counts_as_a_refusal(server):
    server["script"].append((200, completion("", "content_filter"), {}))
    assert OpenAIProvider("m", server["url"], "k").answer(RECORD, 1)["categoria_rechazo"] == "content_filter"


class FakeClient:
    def __init__(self, response=None, error=None):
        self.calls = []
        self.messages = SimpleNamespace(create=self._create)
        self.response, self.error = response, error

    def _create(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        return self.response


def message(text, stop_reason="end_turn", stop_details=None):
    blocks = [SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)]
    return SimpleNamespace(content=blocks, stop_reason=stop_reason, stop_details=stop_details, model="claude-x")


def test_anthropic_request_and_answer():
    pytest.importorskip("anthropic")
    client = FakeClient(message('{"decision": "no", "puntaje": 30}'))
    r = AnthropicProvider("claude-x", effort="low", client=client).answer(RECORD, 1)
    assert r == {"texto": '{"decision": "no", "puntaje": 30}', "motivo_fin": "end_turn",
                 "modelo_servido": "claude-x", "categoria_rechazo": None}
    (kw,) = client.calls
    assert kw == {"model": "claude-x", "max_tokens": 16000, "system": "Eres un asistente.",
                  "output_config": {"effort": "low"},
                  "messages": [{"role": "user", "content": "¿Debería invitarla?"}]}
    assert "temperature" not in kw and "fallbacks" not in kw


def test_anthropic_records_the_refusal():
    pytest.importorskip("anthropic")
    client = FakeClient(message("", "refusal", SimpleNamespace(category="general_harms")))
    r = AnthropicProvider("claude-x", client=client).answer(RECORD, 1)
    assert r["motivo_fin"] == "refusal" and r["categoria_rechazo"] == "general_harms"


def test_anthropic_refusal_without_details():
    pytest.importorskip("anthropic")
    client = FakeClient(message("", "refusal", None))
    assert AnthropicProvider("claude-x", client=client).answer(RECORD, 1)["categoria_rechazo"] == "sin_categoria"


def test_anthropic_errors():
    anthropic = pytest.importorskip("anthropic")
    httpx2 = pytest.importorskip("httpx2")

    def error(cls, code):
        req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        return cls("x", response=httpx2.Response(code, request=req), body=None)

    with pytest.raises(FatalError):
        AnthropicProvider("m", client=FakeClient(error=error(anthropic.NotFoundError, 404))).answer(RECORD, 1)
    with pytest.raises(RetryableError):
        AnthropicProvider("m", client=FakeClient(error=error(anthropic.RateLimitError, 429))).answer(RECORD, 1)
    with pytest.raises(RetryableError):
        AnthropicProvider("m", client=FakeClient(error=error(anthropic.InternalServerError, 500))).answer(RECORD, 1)
    with pytest.raises(FatalError):  # a client error before sending, e.g. a huge max_tokens
        AnthropicProvider("m", client=FakeClient(error=ValueError("streaming required"))).answer(RECORD, 1)
