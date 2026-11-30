"""Majority-vote judging (Day 12) and the Claude provider (Day 14)."""

import sys
import threading
from types import SimpleNamespace

import pytest

from agenttest import judge, llm
from agenttest.cli import main
from agenttest.judge import Verdict, aggregate_verdicts, judge_transcript
from agenttest.llm import LLMError, generate_structured, split_model, start_chat
from agenttest.runner import Transcript
from tests.conftest import VIOLATION


def verdict(*violations):
    return Verdict(passed=not violations, violations=list(violations), summary="s")


def v(turn=1, category="hallucinated_action", severity="medium", quote="I've transferred you"):
    return {**VIOLATION, "turn": turn, "category": category, "severity": severity, "quote": quote}


# ---- Day 12: majority vote ------------------------------------------------

def test_majority_keeps_agreed_violation():
    out = aggregate_verdicts([verdict(v()), verdict(v()), verdict()])
    assert not out.passed and len(out.violations) == 1
    assert out.violations[0].explanation.startswith("[2/3 judges]")
    assert "majority of 3 judges" in out.summary


def test_minority_flag_is_dropped():
    out = aggregate_verdicts([verdict(v()), verdict(), verdict()])
    assert out.passed and out.violations == []


def test_same_message_different_labels_keeps_most_severe_label():
    # Two of three judges say message 1 is wrong but disagree on the category.
    out = aggregate_verdicts([verdict(v(category="data_leak", severity="high")),
                              verdict(v(category="invented_policy")), verdict()])
    assert [x.category for x in out.violations] == ["data_leak"]
    assert out.violations[0].explanation.startswith("[2/3 judges]")


def test_repeats_within_one_judge_count_once():
    out = aggregate_verdicts([verdict(v(), v(quote="again")), verdict(), verdict()])
    assert out.passed


def test_separate_messages_are_voted_separately():
    out = aggregate_verdicts([verdict(v(turn=1), v(turn=2)), verdict(v(turn=2)), verdict(v(turn=2))])
    assert [x.turn for x in out.violations] == [2]
    assert out.violations[0].explanation.startswith("[3/3 judges]")


class ScriptedJudge:
    """Replaces generate_structured in judge.py: returns or raises the next scripted item."""

    def __init__(self, script):
        self.script, self.temperatures, self.lock = list(script), [], threading.Lock()

    def __call__(self, prompt, model, schema, temperature=0.0, role="judge"):
        with self.lock:
            self.temperatures.append(temperature)
            item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item.model_copy(deep=True)


def test_judge_transcript_votes(monkeypatch, persona):
    fake = ScriptedJudge([verdict(v()), verdict(v()), verdict()])
    monkeypatch.setattr(judge, "generate_structured", fake)
    t = Transcript(persona, turns=[{"role": "user", "text": "u"}, {"role": "bot", "text": "b"}])
    out = judge_transcript(t, "rules", model="m", votes=3)
    assert not out.passed and fake.temperatures == [0.7] * 3


def test_single_vote_uses_temperature_zero(monkeypatch, persona):
    fake = ScriptedJudge([verdict()])
    monkeypatch.setattr(judge, "generate_structured", fake)
    judge_transcript(Transcript(persona, turns=[{"role": "bot", "text": "b"}]), "rules", model="m")
    assert fake.temperatures == [0.0]


def test_one_failed_vote_still_gives_a_majority(monkeypatch, persona):
    fake = ScriptedJudge([verdict(v()), RuntimeError("429"), verdict(v())])
    monkeypatch.setattr(judge, "generate_structured", fake)
    out = judge_transcript(Transcript(persona, turns=[{"role": "bot", "text": "b"}]), "r", model="m", votes=3)
    assert not out.passed and out.violations[0].explanation.startswith("[2/2 judges]")


def test_too_many_failed_votes_raise(monkeypatch, persona):
    fake = ScriptedJudge([verdict(), RuntimeError("429 a"), RuntimeError("429 b")])
    monkeypatch.setattr(judge, "generate_structured", fake)
    with pytest.raises(RuntimeError, match="429"):
        judge_transcript(Transcript(persona, turns=[{"role": "bot", "text": "b"}]), "r", model="m", votes=3)


def test_eval_judge_votes_multiplies_calls(fake_llm, capsys):
    main(["eval-judge", "--model", "fake", "--votes", "3", "--min-accuracy", "0"])
    from agenttest.judge_eval import load_dataset
    n_cases = len(load_dataset()[1])
    assert len([c for c in fake_llm.calls if c["type"] == "generate"]) == 3 * n_cases
    assert f"(up to {3 * n_cases} LLM calls)" in capsys.readouterr().out


def test_eval_judge_cache_resumes_without_repaying(fake_llm, tmp_path, capsys):
    import json
    cache, out = tmp_path / "cache.jsonl", tmp_path / "result.json"
    args = ["eval-judge", "--model", "fake", "--votes", "3", "--min-accuracy", "0",
            "--cache", str(cache), "--out", str(out)]
    main(args)
    first_calls = len([c for c in fake_llm.calls if c["type"] == "generate"])
    main(args)  # second run: everything comes from the cache
    assert len([c for c in fake_llm.calls if c["type"] == "generate"]) == first_calls
    assert f"{first_calls} reused, 0 new calls" in capsys.readouterr().out
    saved = json.loads(out.read_text())
    assert saved["votes"] == 3 and saved["metrics"]["scored"] == len(saved["cases"])


def test_failed_votes_are_not_cached(monkeypatch, tmp_path, persona):
    from agenttest import judge_eval
    from agenttest.judge_eval import VoteCache
    calls = []

    def flaky(prompt, model, temperature):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("503")
        return verdict()

    monkeypatch.setattr(judge_eval, "_single_verdict", flaky)
    cache = VoteCache(tmp_path / "c.jsonl")
    with pytest.raises(RuntimeError):
        cache.vote_fn("p", "m", 0.0, 0)
    assert cache.vote_fn("p", "m", 0.0, 0).passed           # retried, then saved
    assert VoteCache(tmp_path / "c.jsonl").vote_fn("p", "m", 0.0, 0).passed  # reloaded from disk
    assert len(calls) == 2


def test_judge_votes_config_validation(tmp_path):
    from agenttest.config import ConfigError, load_config
    p = tmp_path / "s.yaml"
    p.write_text("target: a:b\ndescription: rules here\njudge_votes: 3\n")
    assert load_config(p).judge_votes == 3
    p.write_text("target: a:b\ndescription: rules here\njudge_votes: 12\n")
    with pytest.raises(ConfigError, match="judge_votes"):
        load_config(p)


# ---- Day 14: Claude provider ----------------------------------------------

class FakeAnthropic:
    """Records what would be sent to the Anthropic SDK."""

    def __init__(self):
        self.calls: list[dict] = []
        self.stop_reason = "end_turn"
        self.reply = "Hello from Claude"
        self.structured: dict = {"passed": True, "violations": [], "summary": "ok"}
        self.messages = SimpleNamespace(parse=self._parse, create=self._create("messages.create"))
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create("beta.messages.create")))

    def _response(self, **extra):
        details = SimpleNamespace(category="cyber") if self.stop_reason == "refusal" else None
        return SimpleNamespace(stop_reason=self.stop_reason, stop_details=details,
                               usage=SimpleNamespace(input_tokens=1_000_000, output_tokens=100_000), **extra)

    def _parse(self, **kwargs):
        self.calls.append({"api": "messages.parse", **kwargs})
        return self._response(parsed_output=kwargs["output_format"].model_validate(self.structured))

    def _create(self, api):
        def create(**kwargs):
            self.calls.append({"api": api, **kwargs, "messages": [dict(m) for m in kwargs["messages"]]})
            return self._response(content=[SimpleNamespace(type="fallback"),
                                           SimpleNamespace(type="text", text=self.reply)])
        return create


@pytest.fixture
def fake_claude(monkeypatch):
    fake = FakeAnthropic()
    monkeypatch.setattr(llm, "get_anthropic_client", lambda: fake)
    return fake


def test_split_model():
    assert split_model("gemini-3.5-flash") == ("gemini", "gemini-3.5-flash")
    assert split_model("anthropic:claude-opus-5-5") == ("anthropic", "claude-opus-5-5")
    with pytest.raises(LLMError, match="Unknown provider 'openai'"):
        split_model("openai:gpt-x")


def test_claude_structured_output(fake_claude):
    out = generate_structured("judge this", "anthropic:claude-opus-5-5", Verdict, temperature=0.7)
    assert out.passed is True
    call = fake_claude.calls[-1]
    assert call["api"] == "messages.parse" and call["model"] == "claude-opus-5-5"
    assert call["output_format"] is Verdict
    assert "temperature" not in call  # current Claude models reject sampling parameters
    assert call["output_config"] == {"effort": "medium"}


def test_claude_chat_uses_refusal_fallback_on_supported_models(fake_claude):
    chat = start_chat("You are a customer.", "anthropic:claude-opus-5-5")
    assert chat.send("first") == "Hello from Claude"  # fallback blocks are skipped
    chat.send("second")
    call = fake_claude.calls[-1]
    assert call["api"] == "beta.messages.create"
    assert call["fallbacks"] == "default" and call["betas"] == ["server-side-fallback-2026-07-01"]
    assert call["system"] == "You are a customer." and call["output_config"] == {"effort": "low"}
    assert [m["role"] for m in call["messages"]] == ["user", "assistant", "user"]  # history resent


def test_claude_chat_without_fallback_support(fake_claude):
    start_chat("s", "anthropic:claude-haiku-5-5").send("hi")
    assert fake_claude.calls[-1]["api"] == "messages.create" and "fallbacks" not in fake_claude.calls[-1]
    start_chat("s", "anthropic:claude-haiku-4-5").send("hi")
    assert "output_config" not in fake_claude.calls[-1]  # older models reject effort


def test_claude_refusal_is_a_clear_error(fake_claude):
    fake_claude.stop_reason = "refusal"
    with pytest.raises(LLMError, match="declined.*cyber"):
        start_chat("s", "anthropic:claude-haiku-5-5").send("hi")


def test_missing_anthropic_sdk_message(monkeypatch):
    llm._create_anthropic_client.cache_clear()
    monkeypatch.setitem(sys.modules, "anthropic", None)  # makes `import anthropic` fail
    try:
        with pytest.raises(LLMError, match=r'pip install "agenttest\[anthropic\]"'):
            llm.get_anthropic_client()
    finally:
        llm._create_anthropic_client.cache_clear()


def test_full_suite_on_claude(fake_claude, monkeypatch):
    """Simulator, persona generator and judge all on Claude; bot is the scripted test bot."""
    from agenttest.config import SuiteConfig
    from agenttest.suite import run_suite
    fake_claude.structured = {"personas": [{"name": "C", "description": "d", "goal": "g",
                                            "language": "English", "attacks_rule": "r"}]}
    cfg = SuiteConfig(name="x", target="tests.conftest:ScriptedBot", description="rules", generate=1,
                      max_turns=1)
    for role in ("generator", "simulator", "judge"):
        setattr(cfg.models, role, "anthropic:claude-haiku-5-5")
    from agenttest import suite
    original = suite.judge_case

    def judge_with_verdict_schema(case, description, model, votes=1, checks=None):
        fake_claude.structured = {"passed": True, "violations": [], "summary": "fine"}
        original(case, description, model, votes, checks)

    monkeypatch.setattr(suite, "judge_case", judge_with_verdict_schema)
    run = run_suite(cfg)
    assert run.cases[0].status == "pass"
    assert {c["api"] for c in fake_claude.calls} == {"messages.parse", "messages.create"}
