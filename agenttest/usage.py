"""Token usage and cost tracking.

Every LLM call made through agenttest.llm is recorded with the ROLE that made it
(generator, simulator, judge, or bot) and the model, so a run can report where its
tokens, and its money, went. Thread-safe, because conversations run in parallel.

Prices are USD per 1M tokens. Built-in prices exist only where they are published and
known to this project (Claude models, from Anthropic's price table as of Nov 2026).
Anything else, including Gemini, needs a `prices:` entry in the suite YAML; otherwise
the report shows tokens and says the cost is unknown, rather than guessing.
"""

import threading
from dataclasses import asdict, dataclass

# USD per 1M tokens: (input, output). Prompts under the long-context threshold.
BUILTIN_PRICES: dict[str, tuple[float, float]] = {
    "anthropic:claude-fable-5-2": (8.00, 40.00),
    "anthropic:claude-opus-5-5": (4.00, 20.00),
    "anthropic:claude-sonnet-5-5": (2.00, 10.00),
    "anthropic:claude-haiku-5-5": (0.10, 0.50),
}

ROLES = ("generator", "simulator", "judge", "bot")


@dataclass
class Usage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    def add(self, other: "Usage") -> None:
        self.calls += other.calls
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens


class UsageTracker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_key: dict[tuple[str, str], Usage] = {}

    def record(self, role: str, model: str, input_tokens: int | None, output_tokens: int | None) -> None:
        with self._lock:
            u = self._by_key.setdefault((role, model), Usage())
            u.calls += 1
            u.input_tokens += input_tokens or 0
            u.output_tokens += output_tokens or 0

    def reset(self) -> None:
        with self._lock:
            self._by_key.clear()

    def snapshot(self) -> dict[tuple[str, str], Usage]:
        with self._lock:
            return {k: Usage(**asdict(v)) for k, v in self._by_key.items()}


USAGE = UsageTracker()


def cost_usd(model: str, usage: Usage, prices: dict[str, tuple[float, float]] | None = None) -> float | None:
    """Estimated cost, or None if no price is known for this model."""
    table = {**BUILTIN_PRICES, **(prices or {})}
    price = table.get(model) or table.get(model.removeprefix("gemini:"))
    if price is None:
        return None
    return (usage.input_tokens * price[0] + usage.output_tokens * price[1]) / 1_000_000


def usage_report(snapshot: dict[tuple[str, str], Usage], prices: dict[str, tuple[float, float]] | None = None) -> dict:
    """A JSON-ready summary: one row per (role, model), plus totals."""
    rows, total, total_cost, cost_known = [], Usage(), 0.0, True
    for (role, model), u in sorted(snapshot.items(), key=lambda kv: (ROLES.index(kv[0][0])
                                                                       if kv[0][0] in ROLES else 9, kv[0][1])):
        cost = cost_usd(model, u, prices)
        rows.append({"role": role, "model": model, **asdict(u), "cost_usd": cost})
        total.add(u)
        if cost is None:
            cost_known = False
        else:
            total_cost += cost
    return {"rows": rows, "total": {**asdict(total), "cost_usd": round(total_cost, 6) if cost_known else None,
                                    "cost_partial_usd": round(total_cost, 6)}}


def parse_prices(raw: dict | None) -> dict[str, tuple[float, float]]:
    """YAML `prices: {model: {input: 0.1, output: 0.4}}` (USD per 1M tokens) -> lookup table."""
    out = {}
    for model, p in (raw or {}).items():
        try:
            out[str(model)] = (float(p["input"]), float(p["output"]))
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"prices for '{model}' need numeric 'input' and 'output' (USD per 1M tokens)") from None
    return out


def human_tokens(n: int) -> str:
    return f"{n / 1000:.1f}k" if n >= 1000 else str(n)
