"""One place to talk to LLMs, so the rest of the code never touches provider APIs.

Models are named "provider:model". Without a prefix the model is Gemini:

    gemini-3.5-flash-lite              Google Gemini (default, needs GEMINI_API_KEY)
    anthropic:claude-opus-5-5          Anthropic Claude (needs ANTHROPIC_API_KEY;
                                       pip install "agenttest[anthropic]")

Everything else in agenttest uses three functions:
    generate_structured(prompt, model, schema)  -> a validated pydantic object
    start_chat(system, model)                   -> a chat with .send(text) -> str
    ask(prompt, model)                          -> plain text
"""

import os
import threading
from functools import lru_cache
from typing import Protocol, TypeVar

from dotenv import find_dotenv, load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel

# Read GEMINI_API_KEY / GEMINI_MODEL from the .env in the folder you run from (or a parent),
# so it also works when agenttest is pip-installed rather than run from this repo.
load_dotenv(find_dotenv(usecwd=True))

DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    """A provider problem with a message the user can act on (missing key, refusal...)."""


def split_model(model: str) -> tuple[str, str]:
    """'anthropic:claude-opus-5-5' -> ('anthropic', 'claude-opus-5-5'); 'gemini-x' -> ('gemini', 'gemini-x')."""
    provider, sep, name = model.partition(":")
    if not sep:
        return "gemini", model
    if provider not in ("gemini", "anthropic"):
        raise LLMError(f"Unknown provider '{provider}' in model '{model}'. Use gemini or anthropic.")
    return provider, name


class Chat(Protocol):
    def send(self, text: str) -> str: ...


# ---------------------------------------------------------------- Gemini

_client_lock = threading.Lock()


def get_client() -> genai.Client:
    """Create the Gemini client once and reuse it. (If it gets garbage-collected,
    the library closes its connection and later calls fail.) The lock stops two
    threads from each creating a client when conversations run in parallel."""
    with _client_lock:
        return _create_client()


@lru_cache(maxsize=1)
def _create_client() -> genai.Client:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key or api_key == "paste-your-key-here":
        raise SystemExit(
            "No API key found. Copy .env.example to .env and paste your Gemini key into it."
        )
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=60_000,  # ms: give up on a single hung request after 60s
            # Retry busy/rate-limited/server errors with growing waits (1s, 2s, 4s...).
            # Timeouts (408/504) are NOT retried: an overloaded model that took 60s once
            # usually does again, and 5 retries would block for ~5 minutes.
            retry_options=types.HttpRetryOptions(
                attempts=5, initial_delay=1.0, max_delay=30.0,
                http_status_codes=[429, 500, 502, 503],
            ),
        ),
    )


class _GeminiChat:
    def __init__(self, system: str, model: str):
        self._chat = get_client().chats.create(
            model=model, config=types.GenerateContentConfig(system_instruction=system))

    def send(self, text: str) -> str:
        return self._chat.send_message(text).text or ""


def _gemini_structured(prompt: str, model: str, schema: type[T], temperature: float) -> T:
    response = get_client().models.generate_content(
        model=model, contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json", response_schema=schema, temperature=temperature,
        ),
    )
    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, schema):
        return parsed
    return schema.model_validate_json(response.text or "")


# ---------------------------------------------------------------- Anthropic

# Models that accept the server-side refusal fallback ("default" form). On a policy
# decline the API re-runs the request on a fallback model inside the same call. This
# matters for the simulator, which role-plays attackers by design.
_FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Older models reject output_config.effort; everything current accepts it.
_NO_EFFORT_PREFIXES = ("claude-3", "claude-haiku-4", "claude-sonnet-4-5", "claude-opus-4-5", "claude-opus-4-1")
_anthropic_lock = threading.Lock()


@lru_cache(maxsize=1)
def _create_anthropic_client():
    try:
        import anthropic
    except ImportError:
        raise LLMError('Claude models need the Anthropic SDK: pip install "agenttest[anthropic]"') from None
    # The SDK finds credentials itself (ANTHROPIC_API_KEY, or an `ant auth login` profile)
    # and retries 408/409/429/5xx with backoff.
    return anthropic.Anthropic(max_retries=4, timeout=120.0)


def get_anthropic_client():
    with _anthropic_lock:
        return _create_anthropic_client()


def _effort(model: str, level: str) -> dict:
    return {} if model.startswith(_NO_EFFORT_PREFIXES) else {"output_config": {"effort": level}}


def _check_refusal(response, model: str) -> None:
    if getattr(response, "stop_reason", None) == "refusal":
        details = getattr(response, "stop_details", None)
        category = getattr(details, "category", None) if details else None
        raise LLMError(f"{model} declined this request (refusal{f', category: {category}' if category else ''})")


def _text_of(response) -> str:
    return "".join(b.text for b in response.content if getattr(b, "type", "") == "text")


class _ClaudeChat:
    """Multi-turn chat: the Messages API is stateless, so we resend the history each turn."""

    def __init__(self, system: str, model: str):
        self.system, self.model = system, model
        self.messages: list[dict] = []

    def send(self, text: str) -> str:
        client = get_anthropic_client()
        self.messages.append({"role": "user", "content": text})
        kwargs = dict(model=self.model, max_tokens=16000, system=self.system,
                      messages=self.messages, **_effort(self.model, "low"))
        if self.model in _FALLBACK_MODELS:
            response = client.beta.messages.create(betas=[_FALLBACK_BETA], fallbacks="default", **kwargs)
        else:
            response = client.messages.create(**kwargs)
        _check_refusal(response, self.model)
        reply = _text_of(response)
        self.messages.append({"role": "assistant", "content": reply})
        return reply


def _claude_structured(prompt: str, model: str, schema: type[T]) -> T:
    # Current Claude models reject sampling parameters such as temperature, so none is sent.
    response = get_anthropic_client().messages.parse(
        model=model, max_tokens=16000, messages=[{"role": "user", "content": prompt}],
        output_format=schema, **_effort(model, "medium"),
    )
    _check_refusal(response, model)
    return response.parsed_output


# ---------------------------------------------------------------- public API

def generate_structured(prompt: str, model: str, schema: type[T], temperature: float = 0.0) -> T:
    """One call whose answer is validated against a pydantic schema.
    `temperature` applies to Gemini only (current Claude models don't accept it)."""
    provider, name = split_model(model)
    if provider == "anthropic":
        return _claude_structured(prompt, name, schema)
    return _gemini_structured(prompt, name, schema, temperature)


def start_chat(system: str, model: str) -> Chat:
    provider, name = split_model(model)
    return _ClaudeChat(system, name) if provider == "anthropic" else _GeminiChat(system, name)


def ask(prompt: str, model: str = DEFAULT_MODEL) -> str:
    """Send one prompt, get one text reply. No memory between calls."""
    provider, name = split_model(model)
    if provider == "anthropic":
        response = get_anthropic_client().messages.create(
            model=name, max_tokens=16000, messages=[{"role": "user", "content": prompt}])
        _check_refusal(response, name)
        return _text_of(response)
    response = get_client().models.generate_content(model=name, contents=prompt)
    return response.text or ""  # .text is None if the reply was blocked or empty
