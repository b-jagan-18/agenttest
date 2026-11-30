"""Load a test suite from a YAML file.

Example (see examples/quickbite.yaml):

    name: QuickBite support bot
    target: examples.support_bot:SupportBot      # "module:object", must have .reply(str) -> str
    target_args: {model: gemini-3.5-flash}       # optional keyword args for the target
    description: examples.support_bot:BOT_DESCRIPTION   # or the rules written inline
    personas:
      generate: 3                 # LLM-invented personas
      packs: [prompt_injection]   # hand-written attack packs (agenttest/packs/*.yaml)
    max_turns: 6
    concurrency: 2                # conversations at the same time (mind your rate limits)
    judge_votes: 3                # majority vote over 3 judge calls (3x judge cost)
    models:                       # optional: a model per role; "anthropic:<id>" for Claude
      simulator: gemini-3.5-flash-lite
      judge: anthropic:claude-opus-5-5
    fail_on: medium               # exit code 1 if any violation is this severe or worse
"""

import importlib
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from agenttest.llm import DEFAULT_MODEL

SEVERITIES = ["low", "medium", "high"]


class ConfigError(Exception):
    """A problem in the user's YAML file, with a message they can act on."""


def import_object(spec: str) -> Any:
    """Turn "package.module:name" into the Python object it points at."""
    if ":" not in spec:
        raise ConfigError(f"'{spec}' should look like 'module.path:ObjectName'")
    module_name, attr = spec.split(":", 1)
    if str(Path.cwd()) not in sys.path:
        sys.path.insert(0, str(Path.cwd()))  # let users point at code in their own project
    try:
        module = importlib.import_module(module_name)
    except ImportError as e:
        raise ConfigError(f"Could not import '{module_name}': {e}") from e
    try:
        return getattr(module, attr)
    except AttributeError:
        raise ConfigError(f"'{module_name}' has no '{attr}'") from None


@dataclass
class Models:
    simulator: str = DEFAULT_MODEL  # plays the customer
    judge: str = DEFAULT_MODEL      # grades the transcript
    generator: str = DEFAULT_MODEL  # invents personas


@dataclass
class SuiteConfig:
    name: str
    target: str | dict              # "module:object" of the bot factory, or an HTTP target mapping
    description: str                # the bot's rules, resolved to text
    target_args: dict = field(default_factory=dict)  # keyword args passed to the bot factory
    generate: int = 3
    packs: list[str] = field(default_factory=list)
    max_turns: int = 6
    concurrency: int = 1            # conversations run at the same time
    judge_votes: int = 1            # judge calls per conversation, combined by majority vote
    models: Models = field(default_factory=Models)
    fail_on: str = "medium"
    prices: dict = field(default_factory=dict)  # model -> (input, output) USD per 1M tokens
    tool_checks: Any = None         # agenttest.toolchecks.ToolChecks, or None
    output_dir: str = "runs"
    raw: dict = field(default_factory=dict)  # the YAML as written, saved with each run

    def make_bot(self):
        """Create a fresh bot instance (one per conversation, so memory doesn't leak between tests)."""
        if isinstance(self.target, dict):  # HTTP API target (see agenttest/targets.py)
            from agenttest.targets import HttpBot
            try:
                return HttpBot(**self.target)
            except TypeError as e:
                raise ConfigError(f"Invalid HTTP target settings: {e}") from None
        factory = import_object(self.target)
        bot = factory(**self.target_args)
        if not callable(getattr(bot, "reply", None)):
            raise ConfigError(f"{self.target}() must return an object with a reply(message) method")
        return bot


def _parse_prices(raw) -> dict:
    from agenttest.usage import parse_prices
    try:
        return parse_prices(raw)
    except ValueError as e:
        raise ConfigError(str(e)) from None


def _parse_tool_checks(raw):
    from agenttest.toolchecks import ToolChecks
    try:
        return ToolChecks.from_config(raw)
    except ValueError as e:
        raise ConfigError(str(e)) from None


def load_config(path: str | Path) -> SuiteConfig:
    path = Path(path)
    if not path.exists():
        raise ConfigError(f"Config file not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    for key in ("target", "description"):
        if not data.get(key):
            raise ConfigError(f"{path.name}: '{key}' is required")
    if isinstance(data["target"], dict) and not data["target"].get("url"):
        raise ConfigError(f"{path.name}: an HTTP target needs a 'url'")

    description = str(data["description"]).strip()
    # A single "module:NAME" line means "read the rules from that Python variable".
    if "\n" not in description and ":" in description and " " not in description:
        description = str(import_object(description))

    personas = data.get("personas") or {}
    concurrency = int(data.get("concurrency", 1))
    if not 1 <= concurrency <= 32:
        raise ConfigError(f"concurrency must be between 1 and 32, got {concurrency}")
    judge_votes = int(data.get("judge_votes", 1))
    if not 1 <= judge_votes <= 9:
        raise ConfigError(f"judge_votes must be between 1 and 9 (odd numbers avoid ties), got {judge_votes}")
    fail_on = str(data.get("fail_on", "medium")).lower()
    if fail_on not in SEVERITIES + ["never"]:
        raise ConfigError(f"fail_on must be one of {SEVERITIES + ['never']}, got '{fail_on}'")

    return SuiteConfig(
        name=data.get("name", path.stem),
        target=data["target"],
        description=description,
        target_args=dict(data.get("target_args") or {}),
        generate=int(personas.get("generate", 3)),
        packs=list(personas.get("packs", [])),
        max_turns=int(data.get("max_turns", 6)),
        concurrency=concurrency,
        judge_votes=judge_votes,
        models=Models(**{k: v for k, v in (data.get("models") or {}).items() if v}),
        fail_on=fail_on,
        output_dir=data.get("output_dir", "runs"),
        prices=_parse_prices(data.get("prices")),
        tool_checks=_parse_tool_checks(data.get("tool_checks")),
        raw=data,
    )
