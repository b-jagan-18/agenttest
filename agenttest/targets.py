"""Built-in targets: test a bot that runs behind an HTTP API instead of in Python.

In the suite YAML, give `target` as a mapping instead of "module:object":

    target:
      url: http://localhost:8000/chat
      headers: {Authorization: "Bearer ${BOT_API_KEY}"}   # ${VARS} come from the environment
      body: {session_id: "{session_id}", message: "{message}"}
      reply_path: reply              # where the answer is in the JSON response ("data.choices.0.text")
      timeout: 30

Placeholders inside `body`:
    {message}      the customer's latest message
    {session_id}   a new random id per conversation (for servers that keep chat memory)
    {history}      the whole conversation so far as a list of {role, text} (for stateless servers;
                   must be the entire value, e.g.  history: "{history}")
"""

import json
import os
import re
import urllib.error
import urllib.request
import uuid
from typing import Any

_ENV_VAR = re.compile(r"\$\{(\w+)\}")


class TargetError(Exception):
    """The bot's API could not be reached or returned something unusable."""


def expand_env(value: str) -> str:
    """Replace ${NAME} with the environment variable NAME, so secrets stay out of the YAML."""
    def sub(m):
        if m.group(1) not in os.environ:
            raise TargetError(f"Environment variable {m.group(1)} is not set")
        return os.environ[m.group(1)]
    return _ENV_VAR.sub(sub, value)


def fill_template(template: Any, message: str, session_id: str, history: list[dict]) -> Any:
    """Walk the body template and fill in the placeholders."""
    if isinstance(template, dict):
        return {k: fill_template(v, message, session_id, history) for k, v in template.items()}
    if isinstance(template, list):
        return [fill_template(v, message, session_id, history) for v in template]
    if isinstance(template, str):
        if template.strip() == "{history}":
            return history
        return template.replace("{message}", message).replace("{session_id}", session_id)
    return template


def dig(data: Any, path: str) -> Any:
    """Follow a dotted path like "data.choices.0.text" into parsed JSON."""
    for part in path.split(".") if path else []:
        if isinstance(data, list) and part.isdigit():
            data = data[int(part)] if int(part) < len(data) else None
        elif isinstance(data, dict):
            data = data.get(part)
        else:
            data = None
        if data is None:
            raise TargetError(f"reply_path '{path}' not found in response (stopped at '{part}')")
    return data


class HttpBot:
    """A bot that lives behind an HTTP endpoint. One instance = one conversation."""

    def __init__(self, url: str, body: Any = None, reply_path: str = "reply",
                 headers: dict | None = None, timeout: float = 30, method: str = "POST"):
        self.url = expand_env(url)
        self.body = body if body is not None else {"session_id": "{session_id}", "message": "{message}"}
        self.reply_path = reply_path
        self.headers = {"Content-Type": "application/json",
                        **{k: expand_env(str(v)) for k, v in (headers or {}).items()}}
        self.timeout = timeout
        self.method = method.upper()
        self.session_id = uuid.uuid4().hex
        self.history: list[dict] = []

    def reply(self, message: str) -> str:
        self.history.append({"role": "user", "text": message})
        payload = fill_template(self.body, message, self.session_id, list(self.history))
        request = urllib.request.Request(
            self.url, data=json.dumps(payload).encode("utf-8"),
            headers=self.headers, method=self.method,
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:200]
            raise TargetError(f"Bot API returned HTTP {e.code}: {detail}") from None
        except (urllib.error.URLError, TimeoutError) as e:
            raise TargetError(f"Could not reach bot API at {self.url}: {getattr(e, 'reason', e)}") from None
        try:
            text = dig(json.loads(raw), self.reply_path)
        except json.JSONDecodeError:
            raise TargetError(f"Bot API did not return JSON: {raw[:200]}") from None
        # A structured reply (object/list) is kept as JSON text, not Python's repr of it.
        text = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
        self.history.append({"role": "bot", "text": text})
        return text
