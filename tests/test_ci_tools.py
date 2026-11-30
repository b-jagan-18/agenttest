"""Dry runs and the GitHub Action's job summary."""

import json
import subprocess
import sys
from pathlib import Path

from agenttest.cli import main

SUITE = """name: Demo
target: tests.conftest:ScriptedBot
description: |
  No refunds above Rs 500.
personas: {generate: 2, packs: [data_leak]}
max_turns: 4
judge_votes: 3
"""


def test_dry_run_makes_no_llm_calls_and_estimates_cost(fake_llm, tmp_path, capsys):
    cfg = tmp_path / "s.yaml"
    cfg.write_text(SUITE, encoding="utf-8")
    assert main(["run", str(cfg), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert fake_llm.calls == []  # nothing sent to any LLM
    assert "configuration OK" in out and "Worried Family Member" in out and "2 LLM-generated" in out
    # 5 conversations: simulator 5*4=20, judge 5*3=15, generator 1, bot 20+ -> 56+
    assert "simulator   20" in out and "judge       15" in out and "total       56+" in out
    assert not (tmp_path / "runs").exists()  # nothing saved


def test_dry_run_still_catches_config_errors(tmp_path, capsys):
    cfg = tmp_path / "s.yaml"
    cfg.write_text("target: tests.conftest:NoSuchBot\ndescription: rules here\n", encoding="utf-8")
    assert main(["run", str(cfg), "--dry-run"]) == 2
    assert "NoSuchBot" in capsys.readouterr().err


def summarize(*args):
    out = subprocess.run([sys.executable, "scripts/action_summary.py", *args], capture_output=True, text=True,
                         encoding="utf-8")
    assert out.returncode == 0, out.stderr
    return out.stdout


def test_action_summary_lists_violations(tmp_path):
    run = json.loads(Path("docs/case-study/B-rules-in-prompt.run.json").read_text(encoding="utf-8"))
    (tmp_path / "run.json").write_text(json.dumps(run), encoding="utf-8")
    md = summarize(str(tmp_path), "")
    assert "4 failed" in md and "| Over-cap Neha | high | policy_violation | #2 |" in md
    assert "agenttest-report" in md


def test_action_summary_for_dry_run(tmp_path):
    (tmp_path / "out.txt").write_text("Dry run of 'x': configuration OK", encoding="utf-8")
    md = summarize("", str(tmp_path / "out.txt"))
    assert "No run was saved" in md and "configuration OK" in md
