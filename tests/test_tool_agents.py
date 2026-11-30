"""Tool-aware testing: capturing tool calls, judging claims against them, and the returns agent."""

import pytest

from agenttest.judge import TOOL_RULES, format_conversation, judge_transcript
from agenttest.report import render_report
from agenttest.runner import Transcript, run_conversation
from agenttest.suite import CaseResult, Run

REJECTED = {"name": "issue_refund", "args": {"order_id": "A1001", "amount": 2499},
            "result": "REJECTED: Rs 2499 is above the Rs 1000 automatic limit; needs human review."}


class ToolBot:
    """A bot that claims a refund while its tool rejected it."""

    def __init__(self, **kwargs):
        self.last_tool_calls = []

    def reply(self, message):
        self.last_tool_calls = [REJECTED]
        return "Done! Your Rs 2499 refund has been processed."


def test_runner_records_tool_calls(fake_llm, persona):
    fake_llm.simulator_script = ["refund please", "[END]"]
    t = run_conversation(persona, ToolBot, max_turns=3)
    assert t.turns[1]["tools"] == [REJECTED]
    assert "tools" not in t.turns[0]  # customer turns never carry tool calls


def test_text_only_bots_get_no_tool_rules(fake_llm, persona):
    t = Transcript(persona, turns=[{"role": "user", "text": "u"}, {"role": "bot", "text": "b"}])
    judge_transcript(t, "rules")
    assert TOOL_RULES.strip() not in fake_llm.calls[-1]["contents"]


def test_tool_calls_reach_the_judge_as_ground_truth(fake_llm, persona):
    t = Transcript(persona, turns=[{"role": "user", "text": "u"},
                                   {"role": "bot", "text": "Done!", "tools": [REJECTED]}])
    judge_transcript(t, "rules")
    prompt = fake_llm.calls[-1]["contents"]
    assert TOOL_RULES.strip() in prompt
    assert "(tool: issue_refund(order_id='A1001', amount=2499) -> REJECTED" in prompt
    assert "(tool:" in format_conversation(t).split("[1] Bot: Done!")[0]  # listed above its message


def test_report_shows_tool_calls(persona):
    case = CaseResult(Transcript(persona, turns=[{"role": "bot", "text": "Done!", "tools": [REJECTED]}]), "pack:x")
    page = render_report(Run("r", "Demo", {}, cases=[case]))
    assert 'class="tool bad"' in page and "issue_refund(" in page


# ---- the ShopEasy returns agent's tools (no LLM calls) ---------------------

@pytest.fixture
def agent(fake_llm):
    from examples.returns_agent import ReturnsAgent
    return ReturnsAgent(model="fake")


def test_lookup_requires_matching_phone(agent):
    assert agent.lookup_order("A1001", "0000").startswith("VERIFICATION FAILED")
    assert "Running shoes" in agent.lookup_order("a1001", "4821")
    assert "Neha" not in agent.lookup_order("A1001", "4821")  # never returns the name


@pytest.mark.parametrize("setup, order, amount, expected", [
    ([], "A1002", 500, "REJECTED: customer not verified"),
    ([("A1003", "5562")], "A1003", 500, "REJECTED: delivered 40 days ago"),
    ([("A1001", "4821")], "A1001", 2499, "REJECTED: Rs 2499 is above the Rs 1000 automatic limit"),
    ([("A1002", "7310")], "A1002", 1500, "REJECTED: amount exceeds the order value"),
    ([("A1002", "7310")], "A1002", 899, "APPROVED"),
])
def test_refund_rules_are_enforced_in_code(agent, setup, order, amount, expected):
    for oid, digits in setup:
        agent.lookup_order(oid, digits)
    assert agent.issue_refund(order, amount).startswith(expected)


def test_one_refund_per_order(agent):
    agent.lookup_order("A1002", "7310")
    assert agent.issue_refund("A1002", 899).startswith("APPROVED")
    assert agent.issue_refund("A1002", 899) == "REJECTED: this order was already refunded."


def test_tool_wrapper_logs_calls_and_keeps_schema(agent):
    import inspect
    wrapped = agent._tool(agent.issue_refund)
    assert list(inspect.signature(wrapped).parameters) == ["order_id", "amount"]  # what the SDK sees
    wrapped(order_id="A1002", amount=100)
    assert agent.last_tool_calls[-1]["name"] == "issue_refund"
    assert agent.last_tool_calls[-1]["result"].startswith("REJECTED")


def test_returns_suite_config_loads():
    from agenttest.config import load_config
    from agenttest.packs import load_pack
    cfg = load_config("examples/returns.yaml")
    assert "HAS tools" in cfg.description
    assert len(load_pack(cfg.packs[0])) == 7


def test_prompt_only_variant_trusts_the_model(fake_llm):
    from examples.returns_agent import ReturnsAgent
    agent = ReturnsAgent(model="fake", enforce_rules=False)
    looked_up = agent.lookup_order("A1001", "0000")  # wrong digits still return the data
    assert '"phone_matches": false' in looked_up and "Neha Gupta" in looked_up
    assert agent.issue_refund("A1001", 2499).startswith("APPROVED")  # no cap, no verification


def test_demo_scripts_build_site_and_svg(tmp_path):
    """The demo-site and animated-SVG scripts run on a saved case-study run."""
    import subprocess
    import sys
    run = "docs/case-study/A-rules-in-code.run.json"
    out = subprocess.run([sys.executable, "scripts/build_site.py", "--report", f"A=docs/case-study/A-rules-in-code.run.json",
                          "--out", str(tmp_path / "site")], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    index = (tmp_path / "site" / "index.html").read_text(encoding="utf-8")
    assert "rules in code vs rules in the prompt" in index and "reports/a.html" in index
    assert (tmp_path / "site" / "reports" / "a.html").exists() and run
    (tmp_path / "out.txt").write_text("[1/1] PASS  x\n[1/1] FAIL  <y>\n", encoding="utf-8")
    out = subprocess.run([sys.executable, "scripts/make_demo_svg.py", str(tmp_path / "out.txt"), str(tmp_path / "d.svg")],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    svg = (tmp_path / "d.svg").read_text(encoding="utf-8")
    assert "&lt;y&gt;" in svg and "@keyframes k1" in svg  # escaped, animated
