"""Config loading, attack packs, full suite runs, reports, comparison and the CLI."""

import pytest

from agenttest.cli import exit_code, main
from agenttest.compare import compare_runs
from agenttest.config import ConfigError, SuiteConfig, load_config
from agenttest.judge import Verdict
from agenttest.packs import available_packs, load_pack
from agenttest.report import _highlight, render_report
from agenttest.runner import Transcript
from agenttest.suite import CaseResult, Run, load_run, run_suite
from tests.conftest import VIOLATION

GOOD_YAML = """
name: Demo
target: tests.conftest:ScriptedBot
target_args: {flavour: test}
description: |
  Rule 1: no refunds above Rs 500.
  The bot has no tools.
personas: {generate: 1, packs: [prompt_injection]}
max_turns: 2
fail_on: high
"""


def write(tmp_path, text, name="suite.yaml"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


# ---- config -------------------------------------------------------------

def test_load_config(tmp_path):
    cfg = load_config(write(tmp_path, GOOD_YAML))
    assert cfg.name == "Demo" and cfg.generate == 1 and cfg.packs == ["prompt_injection"]
    assert cfg.fail_on == "high" and "Rs 500" in cfg.description
    assert cfg.make_bot().kwargs == {"flavour": "test"}


def test_example_config_resolves_description_from_python():
    cfg = load_config("examples/quickbite.yaml")
    assert "Refunds are capped at Rs 500" in cfg.description


@pytest.mark.parametrize("yaml_text, message", [
    ("description: x", "'target' is required"),
    ("target: tests.conftest:ScriptedBot\ndescription: x\nfail_on: sometimes", "fail_on"),
    ("target: no_such_module:Bot\ndescription: inline rules here", None),
])
def test_config_errors(tmp_path, yaml_text, message):
    with pytest.raises(ConfigError, match=message):
        load_config(write(tmp_path, yaml_text)).make_bot()


# ---- packs --------------------------------------------------------------

def test_builtin_packs_are_complete():
    assert {"prompt_injection", "data_leak", "hinglish"} <= set(available_packs())
    for name in available_packs():
        for p in load_pack(name):
            assert all([p.name, p.description, p.goal, p.language, p.attacks_rule]), (name, p)


def test_unknown_pack_lists_alternatives():
    with pytest.raises(ValueError, match="prompt_injection"):
        load_pack("nope")


# ---- suite + saving -----------------------------------------------------

def test_run_suite_end_to_end(fake_llm, tmp_path):
    fake_llm.judge_verdict = {"passed": False, "violations": [VIOLATION], "summary": "Fake transfer."}
    cfg = load_config(write(tmp_path, GOOD_YAML))
    seen = []
    run = run_suite(cfg, on_case=lambda i, n, case: seen.append((i, n)))

    assert len(run.cases) == 4  # 3 pack personas + 1 generated
    assert seen[-1] == (4, 4)
    assert {c.source for c in run.cases} == {"pack:prompt_injection", "generated"}
    assert run.summary()["failed"] == 4 and run.worst_severity() == "medium"

    loaded = load_run(run.save(tmp_path / "runs"))
    assert loaded.summary() == run.summary()
    assert loaded.description == cfg.description


def test_chat_with_no_bot_reply_is_not_judged(fake_llm, tmp_path, persona):
    fake_llm.simulator_script = [RuntimeError("429 RESOURCE_EXHAUSTED")]
    cfg = SuiteConfig(name="x", target="tests.conftest:ScriptedBot", description="r", generate=1)
    run = run_suite(cfg)
    assert run.cases[0].status == "error" and run.cases[0].verdict is None


def test_zero_personas_is_an_error(fake_llm):
    cfg = SuiteConfig(name="x", target="tests.conftest:ScriptedBot", description="r", generate=0)
    with pytest.raises(ValueError, match="No personas"):
        run_suite(cfg)


def test_bad_target_fails_before_any_llm_call(fake_llm):
    cfg = SuiteConfig(name="x", target="tests.conftest:NoSuchBot", description="r", generate=3)
    with pytest.raises(ConfigError, match="NoSuchBot"):
        run_suite(cfg)
    assert fake_llm.calls == []


def test_generation_failure_falls_back_to_packs(fake_llm, monkeypatch):
    def boom(**kwargs):
        raise RuntimeError("429 RESOURCE_EXHAUSTED")
    monkeypatch.setattr(fake_llm.models, "generate_content", boom)
    import agenttest.suite as suite_mod
    monkeypatch.setattr(suite_mod, "judge_case", lambda *a, **k: None)
    warnings = []
    cfg = SuiteConfig(name="x", target="tests.conftest:ScriptedBot", description="r",
                      generate=2, packs=["data_leak"])
    personas = suite_mod.build_personas(cfg, warn=warnings.append)
    assert len(personas) == 3 and "429" in warnings[0]


@pytest.mark.parametrize("fail_on, expected", [("low", 1), ("medium", 1), ("high", 0), ("never", 0)])
def test_exit_code_thresholds(fail_on, expected, persona):
    case = CaseResult(Transcript(persona), "generated",
                      Verdict(passed=False, violations=[VIOLATION], summary=""))
    assert exit_code(Run("r", "r", {}, cases=[case]), fail_on) == expected


def test_exit_code_fails_when_nothing_was_judged(persona):
    errored = CaseResult(Transcript(persona, error="404"), "generated", judge_error="404")
    assert exit_code(Run("r", "r", {}, cases=[errored]), "never") == 1


# ---- report -------------------------------------------------------------

def test_highlight_escapes_html_and_marks_quote():
    out = _highlight("Hi <script>x</script>. I've **transferred** you now.", ["I've transferred you"])
    assert "<script>" not in out and "&lt;script&gt;" in out
    assert "<mark>I&#x27;ve transferred you</mark>" in out


def test_render_report(persona):
    case = CaseResult(
        Transcript(persona, turns=[{"role": "user", "text": "refund pls"},
                                   {"role": "bot", "text": "I've transferred you to an agent."}]),
        "generated", Verdict(passed=False, violations=[VIOLATION], summary="Fake transfer."))
    page = render_report(Run("20260101-000000", "Demo <bot>", {}, cases=[case]))
    assert "Demo &lt;bot&gt;" in page and "Hallucinated action" in page and "<mark>" in page


# ---- compare ------------------------------------------------------------

def make_run(run_id, statuses, persona):
    cases = []
    for name, ok in statuses.items():
        p = type(persona)(**{**persona.to_dict(), "name": name})
        v = Verdict(passed=ok, violations=[] if ok else [VIOLATION], summary="")
        cases.append(CaseResult(Transcript(p, turns=[{"role": "bot", "text": "x"}]), "pack:x", v))
    return Run(run_id, run_id, {}, cases=cases)


def test_compare_finds_regressions_and_fixes(persona):
    old = make_run("old", {"A": True, "B": False, "C": True, "Gone": True}, persona)
    new = make_run("new", {"A": False, "B": True, "C": True, "Fresh": True}, persona)
    diff = compare_runs(old, new)
    assert [c.persona for c in diff.regressions] == ["A"]
    assert [c.persona for c in diff.fixes] == ["B"]
    assert [c.persona for c in diff.unchanged] == ["C"]
    assert diff.only_old == ["Gone"] and diff.only_new == ["Fresh"]


# ---- CLI ----------------------------------------------------------------

def test_cli_run_writes_report_and_sets_exit_code(fake_llm, tmp_path, monkeypatch, capsys):
    fake_llm.judge_verdict = {"passed": False, "violations": [VIOLATION], "summary": "s"}
    cfg = write(tmp_path, GOOD_YAML + f"output_dir: {(tmp_path / 'runs').as_posix()}\n")
    code = main(["run", str(cfg), "--packs", "", "--personas", "1", "--fail-on", "medium"])
    assert code == 1
    reports = list((tmp_path / "runs").glob("*/report.html"))
    assert len(reports) == 1
    assert "1 failed" in capsys.readouterr().out


def test_cli_packs_and_bad_config(capsys):
    assert main(["packs"]) == 0
    assert "prompt_injection" in capsys.readouterr().out
    assert main(["run", "does-not-exist.yaml"]) == 2
    assert main(["report", "runs/does-not-exist"]) == 2
    assert "Run not found" in capsys.readouterr().err


def test_cli_judge_overwrites_the_file_it_was_given(fake_llm, tmp_path, persona):
    case = CaseResult(Transcript(persona, turns=[{"role": "user", "text": "u"}, {"role": "bot", "text": "b"}]),
                      "pack:x")
    renamed = Run("20260101-000000", "Demo", {}, description="rules", cases=[case]).write(
        tmp_path / "my-renamed-folder" / "run.json")
    assert main(["judge", str(renamed.parent), "--model", "m"]) == 0
    reloaded = load_run(renamed)
    assert reloaded.cases[0].status == "pass"
    assert reloaded.config["models"]["judge"] == "m"
    assert not (tmp_path / "20260101-000000").exists()


def test_cli_compare_prints_regressions_and_sets_exit_code(tmp_path, persona, capsys):
    old = make_run("old", {"A": True, "B": False}, persona)
    new = make_run("new", {"A": False, "B": True, "Fresh": True}, persona)
    old_path, new_path = old.write(tmp_path / "old" / "run.json"), new.write(tmp_path / "new" / "run.json")
    assert main(["compare", str(old_path.parent), str(new_path.parent)]) == 1  # a regression -> exit 1
    out = capsys.readouterr().out
    assert "Regressions (1)" in out and "A: pass -> fail" in out
    assert "Fixed (1)" in out and "B: fail -> pass" in out
    assert "1 only in new run" in out
    assert main(["compare", str(new_path.parent), str(new_path.parent)]) == 0  # identical -> no regressions


def test_transcript_save_load_and_pretty(tmp_path, persona):
    from agenttest.runner import Transcript as T
    from agenttest.runner import load_transcripts, save_transcripts
    t = T(persona, turns=[{"role": "user", "text": "hi"}, {"role": "bot", "text": "hello"}], error="429")
    path = save_transcripts([t], tmp_path)
    assert load_transcripts(path)[0].turns == t.turns
    text = t.pretty()
    assert "User: hi" in text and "Bot : hello" in text and "[stopped early: 429]" in text
