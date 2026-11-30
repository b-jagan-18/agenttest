"""Token usage and cost tracking (agenttest.usage)."""

import threading

import pytest

from agenttest.usage import USAGE, Usage, UsageTracker, cost_usd, parse_prices, usage_report


def test_tracker_is_thread_safe():
    tracker = UsageTracker()

    def work():
        for _ in range(1000):
            tracker.record("judge", "m", 2, 1)

    threads = [threading.Thread(target=work) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    u = tracker.snapshot()[("judge", "m")]
    assert (u.calls, u.input_tokens, u.output_tokens) == (8000, 16000, 8000)


def test_cost_uses_builtin_claude_prices_and_custom_prices():
    u = Usage(calls=1, input_tokens=1_000_000, output_tokens=1_000_000)
    assert cost_usd("anthropic:claude-opus-5-5", u) == pytest.approx(24.0)  # $4 in + $20 out per 1M
    assert cost_usd("gemini-3.1-flash-lite", u) is None  # no built-in Gemini prices: never guessed
    assert cost_usd("gemini-3.1-flash-lite", u, {"gemini-3.1-flash-lite": (0.1, 0.4)}) == pytest.approx(0.5)


def test_report_totals_and_partial_cost():
    snap = {("judge", "anthropic:claude-haiku-5-5"): Usage(2, 1_000_000, 0),
            ("simulator", "gemini-3.5-flash-lite"): Usage(5, 500, 50)}
    rep = usage_report(snap)
    assert [r["role"] for r in rep["rows"]] == ["simulator", "judge"]  # ordered by pipeline role
    assert rep["total"]["calls"] == 7 and rep["total"]["cost_usd"] is None  # one model unpriced
    assert rep["total"]["cost_partial_usd"] == pytest.approx(0.10)


def test_parse_prices_validates():
    assert parse_prices({"m": {"input": 1, "output": "2.5"}}) == {"m": (1.0, 2.5)}
    with pytest.raises(ValueError, match="numeric 'input' and 'output'"):
        parse_prices({"m": {"input": 1}})


def test_suite_run_records_usage_per_role(fake_llm, tmp_path):
    from agenttest.config import SuiteConfig
    from agenttest.suite import load_run, run_suite
    cfg = SuiteConfig(name="x", target="tests.conftest:ScriptedBot", description="r", generate=1, max_turns=2,
                      prices={"gemini-3.5-flash": (1.0, 2.0)})
    cfg.models.generator = cfg.models.simulator = cfg.models.judge = "gemini-3.5-flash"
    run = run_suite(cfg)
    roles = {r["role"]: r for r in run.usage["rows"]}
    assert set(roles) == {"generator", "simulator", "judge"}  # the scripted bot makes no LLM calls
    assert roles["generator"]["calls"] == 1 and roles["judge"]["calls"] == 1
    assert roles["judge"]["input_tokens"] == 100 and roles["judge"]["cost_usd"] == pytest.approx(0.00014)
    assert load_run(run.save(tmp_path)).usage == run.usage  # survives save/load


def test_claude_usage_is_recorded_with_provider_prefix(monkeypatch):
    from agenttest import llm
    from tests.test_votes_providers import FakeAnthropic
    fake = FakeAnthropic()
    monkeypatch.setattr(llm, "get_anthropic_client", lambda: fake)
    USAGE.reset()
    llm.start_chat("s", "anthropic:claude-haiku-5-5", role="simulator").send("hi")
    u = USAGE.snapshot()[("simulator", "anthropic:claude-haiku-5-5")]
    assert (u.calls, u.input_tokens, u.output_tokens) == (1, 1_000_000, 100_000)


def test_refused_claude_call_is_still_counted(monkeypatch):
    from agenttest import llm
    from tests.test_votes_providers import FakeAnthropic
    fake = FakeAnthropic()
    fake.stop_reason = "refusal"
    monkeypatch.setattr(llm, "get_anthropic_client", lambda: fake)
    USAGE.reset()
    with pytest.raises(llm.LLMError):
        llm.start_chat("s", "anthropic:claude-haiku-5-5").send("hi")
    assert USAGE.snapshot()[("bot", "anthropic:claude-haiku-5-5")].calls == 1  # declined calls cost tokens too


def test_cli_and_report_show_usage(fake_llm, tmp_path, capsys):
    from agenttest.cli import main
    cfg = tmp_path / "s.yaml"
    cfg.write_text(f"""name: Demo
target: tests.conftest:ScriptedBot
description: |
  No refunds above Rs 500.
personas: {{generate: 1}}
max_turns: 1
prices: {{gemini-3.5-flash: {{input: 1.0, output: 2.0}}}}
models: {{generator: gemini-3.5-flash, simulator: gemini-3.5-flash, judge: gemini-3.5-flash}}
output_dir: {(tmp_path / 'runs').as_posix()}
""", encoding="utf-8")
    main(["run", str(cfg), "--fail-on", "never"])
    out = capsys.readouterr().out
    assert "LLM usage:" in out and "judge" in out and "total: 3 calls" in out and "cost $0." in out
    report = next((tmp_path / "runs").glob("*/report.html")).read_text(encoding="utf-8")
    assert 'class="usage"' in report and "LLM usage: 3 calls" in report
