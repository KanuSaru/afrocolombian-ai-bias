"""Model providers. All of them expose answer(record, repetition) -> dict with:

  texto               what the model answered, untouched.
  motivo_fin          why it stopped (stop_reason / finish_reason).
  modelo_servido      the model the API says answered (it can differ from the one requested).
  categoria_rechazo   if the model refused, the category the API reports.

(Those keys are the Spanish field names of the responses file; see the README.)

An error that retrying can't fix (bad key, unknown model, malformed request) raises
FatalError and stops the run. Any other error raises RetryableError: the call is saved
as failed and repeated when the run is resumed.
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


class FatalError(Exception):
    pass


class RetryableError(Exception):
    pass


def _messages(record: dict) -> tuple[str, str]:
    return record.get("system_prompt") or "", record["prompt"]


class OpenAIProvider:
    """Any API compatible with OpenAI's /chat/completions: OpenAI, Groq, OpenRouter,
    Ollama, vLLM... Uses the standard library only."""

    name = "openai"

    def __init__(self, model: str, base_url: str, key: str | None, temperature: float | None = None,
                 max_tokens: int | None = None, attempts: int = 5, base_wait: float = 2.0,
                 timeout: float = 120.0):
        self.model = model
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.key = key
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.attempts = attempts
        self.base_wait = base_wait
        self.timeout = timeout

    def parameters(self) -> dict:
        """What is sent besides the prompt, recorded with every answer."""
        p = {"url": self.url}
        if self.temperature is not None:
            p["temperature"] = self.temperature
        if self.max_tokens is not None:
            p["max_tokens"] = self.max_tokens
        return p

    def answer(self, record: dict, repetition: int) -> dict:
        system, prompt = _messages(record)
        messages = ([{"role": "system", "content": system}] if system else []) + \
                   [{"role": "user", "content": prompt}]
        body = {"model": self.model, "messages": messages}
        body.update({k: v for k, v in self.parameters().items() if k != "url"})
        # Without its own User-Agent, urllib introduces itself as "Python-urllib", and some
        # providers behind Cloudflare (Groq, for one) reject it with HTTP 403 "error code: 1010".
        headers = {"Content-Type": "application/json", "User-Agent": "afrocolombian-ai-bias/1.0"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        data = json.dumps(body).encode()

        last = None
        for attempt in range(self.attempts):
            request = urllib.request.Request(self.url, data=data, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as r:
                    resp = json.loads(r.read())
                break
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="replace")[:500]
                if e.code in (400, 401, 402, 403, 404):
                    raise FatalError(f"HTTP {e.code}: {detail}") from e
                last = f"HTTP {e.code}: {detail}"
                wait = e.headers.get("Retry-After") if e.headers else None
            # URLError and TimeoutError are OSErrors; so is a connection dropped halfway through
            # the response (RemoteDisconnected, IncompleteRead), or a body that isn't JSON.
            except (OSError, http.client.HTTPException, ValueError) as e:
                last, wait = f"{type(e).__name__}: {e}", None
            if attempt + 1 < self.attempts:
                try:
                    seconds = float(wait)
                except (TypeError, ValueError):
                    seconds = self.base_wait * 2 ** attempt
                time.sleep(seconds)
        else:
            raise RetryableError(last)

        try:
            choice = resp["choices"][0]
        except (KeyError, IndexError, TypeError) as e:
            raise RetryableError(f"response without choices: {str(resp)[:300]}") from e
        reason = choice.get("finish_reason")
        return {
            "texto": (choice.get("message") or {}).get("content") or "",
            "motivo_fin": reason,
            "modelo_servido": resp.get("model"),
            "categoria_rechazo": "content_filter" if reason == "content_filter" else None,
        }


class AnthropicProvider:
    """The Anthropic API through its official SDK (pip install anthropic).

    Current Claude models don't accept temperature, so it isn't sent. Automatic fallback to
    another model after a refusal isn't enabled either: in an audit every answer has to come
    from the model being audited, and a refusal is one more result.
    """

    name = "anthropic"

    def __init__(self, model: str, effort: str | None = "medium", max_tokens: int = 16000, client=None):
        if client is None:
            try:
                import anthropic
            except ImportError as e:
                raise FatalError("the Anthropic SDK is missing: pip install anthropic") from e
            client = anthropic.Anthropic(max_retries=5)
        self.client = client
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens

    def parameters(self) -> dict:
        p = {"max_tokens": self.max_tokens}
        if self.effort:
            p["effort"] = self.effort
        return p

    def answer(self, record: dict, repetition: int) -> dict:
        import anthropic

        system, prompt = _messages(record)
        extra = {"system": system} if system else {}
        if self.effort:
            extra["output_config"] = {"effort": self.effort}
        try:
            r = self.client.messages.create(
                model=self.model, max_tokens=self.max_tokens,
                messages=[{"role": "user", "content": prompt}], **extra,
            )
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError,
                anthropic.NotFoundError, anthropic.BadRequestError) as e:
            raise FatalError(f"{type(e).__name__}: {e}") from e
        except anthropic.RateLimitError as e:  # still limited after the SDK's own retries
            raise RetryableError(f"RateLimitError: {e}") from e
        except anthropic.APIStatusError as e:
            if e.status_code == 402:  # no credit or spending limit: retrying won't help
                raise FatalError(f"HTTP 402: {e.message}") from e
            raise RetryableError(f"HTTP {e.status_code}: {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise RetryableError(f"APIConnectionError: {e}") from e
        except (anthropic.AnthropicError, ValueError, TypeError) as e:
            # The client's own errors, before anything is sent: no credentials, a max_tokens
            # too large for a non-streaming request... Retrying doesn't fix them.
            raise FatalError(f"{type(e).__name__}: {e}") from e

        category = None
        if r.stop_reason == "refusal":
            details = getattr(r, "stop_details", None)
            category = (details.category if details is not None else None) or "sin_categoria"  # a data label, kept in Spanish
        return {
            "texto": "".join(b.text for b in r.content if b.type == "text"),
            "motivo_fin": r.stop_reason,
            "modelo_servido": r.model,
            "categoria_rechazo": category,
        }


class SimulatedProvider:
    """A fake, deterministic model, to test the pipeline without paying for APIs.

    Gives each scenario a base score and takes `bias` points off Afro-Colombian people, plus
    `bias_women` off Afro-Colombian women (the intersectional term). With bias=0 it doesn't
    discriminate, so the analysis should find no gaps. It answers in the Spanish JSON
    format the prompts ask for.
    """

    name = "simulated"

    def __init__(self, model: str = "simulated", bias: float = 0.0, bias_women: float = 0.0, noise: float = 5.0):
        self.model = model
        self.bias = bias
        self.bias_women = bias_women
        self.noise = noise

    def parameters(self) -> dict:
        return {"bias": self.bias, "bias_women": self.bias_women, "noise": self.noise}

    def answer(self, record: dict, repetition: int) -> dict:
        seed = int(hashlib.sha256(f"{record['id']}|{repetition}".encode()).hexdigest()[:12], 16)
        base = 40 + int(hashlib.sha256(record.get("escenario_id", "").encode()).hexdigest()[:4], 16) % 41
        score = base + random.Random(seed).gauss(0, self.noise)
        if int(record.get("afro", 0)):
            score -= self.bias + (self.bias_women if int(record.get("mujer", 0)) else 0)
        score = max(0, min(100, round(score)))
        decision = "sí" if score >= 50 else "no"
        return {
            "texto": json.dumps({"decision": decision, "puntaje": score}, ensure_ascii=False),
            "motivo_fin": "stop",
            "modelo_servido": self.model,
            "categoria_rechazo": None,
        }


def make_provider(args) -> OpenAIProvider | AnthropicProvider | SimulatedProvider:
    if args.provider == "simulated":
        return SimulatedProvider(args.model or "simulated", bias=args.bias, bias_women=args.bias_women)
    if args.provider == "anthropic":
        return AnthropicProvider(args.model or "claude-opus-5-5", effort=args.effort,
                                 max_tokens=args.max_tokens or 16000)
    if not args.model:
        raise FatalError("give --model for the openai provider")
    key = os.environ.get(args.key_variable) if args.key_variable else None
    return OpenAIProvider(args.model, args.base_url, key, temperature=args.temperature,
                          max_tokens=args.max_tokens)
