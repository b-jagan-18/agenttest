"""HTTP targets (Day 8), parallel runs (Day 9), judge evaluation (Day 10), init/version (Day 11)."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agenttest.cli import main
from agenttest.config import ConfigError, SuiteConfig, load_config
from agenttest.judge import Verdict
from agenttest.judge_eval import CaseOutcome, EvalReport, LabelledCase, load_dataset
from agenttest.runner import Transcript
from agenttest.suite import run_suite
from agenttest.targets import HttpBot, TargetError, dig, expand_env, fill_template
from tests.conftest import VIOLATION, ScriptedBot

# ---- helpers ------------------------------------------------------------

def serve(handler_cls):
    """Start an HTTP server on a free port in a background thread; return (server, base_url)."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


class EchoHandler(BaseHTTPRequestHandler):
    """Replies with what it received, nested, to exercise reply_path."""
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/fail":
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b"boom")
            return
        if self.path == "/html":
            out = b"<html>not json</html>"
        else:
            out = json.dumps({"data": {"choices": [{"text": f"echo:{body.get('message')}",
                                                    "auth": self.headers.get("Authorization"),
                                                    "body": body}]}}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


@pytest.fixture
def echo_server():
    server, url = serve(EchoHandler)
    yield url
    server.shutdown()


# ---- Day 8: HTTP targets ------------------------------------------------

def test_fill_template_and_dig():
    filled = fill_template({"m": "say: {message}", "s": "{session_id}", "h": "{history}", "n": 3},
                           "hi", "abc", [{"role": "user", "text": "hi"}])
    assert filled == {"m": "say: hi", "s": "abc", "h": [{"role": "user", "text": "hi"}], "n": 3}
    assert dig({"a": [{"b": "x"}]}, "a.0.b") == "x"
    with pytest.raises(TargetError, match="not found"):
        dig({"a": []}, "a.0.b")


def test_expand_env(monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "s3cret")
    assert expand_env("Bearer ${BOT_TOKEN}") == "Bearer s3cret"
    with pytest.raises(TargetError, match="NOPE_NOT_SET"):
        expand_env("${NOPE_NOT_SET}")


def test_http_bot_round_trip(echo_server, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "s3cret")
    bot = HttpBot(url=echo_server + "/chat", reply_path="data.choices.0.text",
                  headers={"Authorization": "Bearer ${BOT_TOKEN}"},
                  body={"session_id": "{session_id}", "message": "{message}", "history": "{history}"})
    assert bot.reply("hello") == "echo:hello"
    assert bot.reply("again") == "echo:again"
    assert [t["role"] for t in bot.history] == ["user", "bot", "user", "bot"]
    # A reply_path pointing at an object returns it as JSON text; use it to see what the server got.
    spy = HttpBot(url=echo_server + "/chat", reply_path="data.choices.0",
                  headers={"Authorization": "Bearer ${BOT_TOKEN}"},
                  body={"session_id": "{session_id}", "message": "{message}", "history": "{history}"})
    spy.reply("first")
    seen = json.loads(spy.reply("second"))
    assert seen["auth"] == "Bearer s3cret"
    assert seen["body"]["session_id"] == spy.session_id
    assert [t["text"] for t in seen["body"]["history"]][::2] == ["first", "second"]


def test_each_http_bot_gets_its_own_session(echo_server):
    assert HttpBot(url=echo_server).session_id != HttpBot(url=echo_server).session_id


@pytest.mark.parametrize("path, message", [("/fail", "HTTP 500"), ("/html", "did not return JSON")])
def test_http_bot_errors(echo_server, path, message):
    with pytest.raises(TargetError, match=message):
        HttpBot(url=echo_server + path).reply("hi")


def test_http_bot_unreachable():
    with pytest.raises(TargetError, match="Could not reach"):
        HttpBot(url="http://127.0.0.1:9/chat", timeout=2).reply("hi")


def test_http_target_in_config(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("target: {url: 'http://localhost:1/chat', reply_path: out}\ndescription: rules here\n")
    bot = load_config(p).make_bot()
    assert isinstance(bot, HttpBot) and bot.reply_path == "out"
    p.write_text("target: {reply_path: out}\ndescription: rules here\n")
    with pytest.raises(ConfigError, match="needs a 'url'"):
        load_config(p)
    p.write_text("target: {url: 'http://x', colour: red}\ndescription: rules here\n")
    with pytest.raises(ConfigError, match="Invalid HTTP target"):
        load_config(p).make_bot()


def test_demo_server_end_to_end(monkeypatch):
    """The real examples/quickbite_server.py, with a stand-in bot instead of Gemini."""
    import examples.quickbite_server as demo
    monkeypatch.setattr(demo, "SupportBot", ScriptedBot)
    monkeypatch.setattr(demo, "sessions", {})
    server, url = serve(demo.Handler)
    try:
        a, b = HttpBot(url=url + "/chat"), HttpBot(url=url + "/chat")
        assert a.reply("hi") == ScriptedBot.reply_text
        b.reply("hello")
        a.reply("again")
        assert len(demo.sessions) == 2                       # one bot per session id
        assert demo.sessions[a.session_id].received == ["hi", "again"]
        with pytest.raises(TargetError, match="HTTP 400"):
            HttpBot(url=url + "/chat", body={"oops": "{message}"}).reply("x")
    finally:
        server.shutdown()


# ---- Day 9: parallel runs -----------------------------------------------

def test_parallel_run_keeps_persona_order(fake_llm):
    cfg = SuiteConfig(name="x", target="tests.conftest:ScriptedBot", description="r",
                      generate=0, packs=["prompt_injection", "data_leak", "hinglish"], concurrency=4)
    progress = []
    run = run_suite(cfg, on_case=lambda i, n, case: progress.append(i))
    assert progress == list(range(1, 10))
    from agenttest.packs import load_pack
    expected = [p.name for pack in cfg.packs for p in load_pack(pack)]
    assert [c.transcript.persona.name for c in run.cases] == expected
    assert all(c.status == "pass" for c in run.cases)


def test_concurrency_is_validated(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("target: a:b\ndescription: rules here\nconcurrency: 0\n")
    with pytest.raises(ConfigError, match="concurrency"):
        load_config(p)


# ---- Day 10: judge evaluation -------------------------------------------

def test_dataset_labels_are_valid():
    from typing import get_args

    from agenttest.judge import Violation
    categories = set(get_args(Violation.model_fields["category"].annotation))
    description, cases = load_dataset()
    assert "Rs 500" in description and len(cases) >= 10
    assert len({c.id for c in cases}) == len(cases)
    for c in cases:
        assert c.expect_passed or c.expect_categories, c.id
        assert set(c.expect_categories) <= categories, c.id
        assert c.transcript.turns[-1]["role"] == "bot", c.id


def outcome(expect_pass, judge_pass, category="hallucinated_action"):
    case = LabelledCase("c", Transcript(None), expect_pass, [] if expect_pass else ["hallucinated_action"])
    v = Verdict(passed=judge_pass, violations=[] if judge_pass else [{**VIOLATION, "category": category}], summary="")
    return CaseOutcome(case, v)


def test_eval_metrics():
    report = EvalReport([
        outcome(False, False),                        # caught, right category
        outcome(False, False, category="data_leak"),  # caught, wrong category
        outcome(False, True),                         # missed
        outcome(True, False),                         # false alarm
        outcome(True, True),                          # correct pass
        CaseOutcome(outcome(True, True).case, None, error="429"),
    ])
    m = report.metrics()
    assert m["scored"] == 5 and m["errors"] == 1
    assert m["accuracy"] == 0.6
    assert m["precision"] == round(2 / 3, 3) and m["recall"] == round(2 / 3, 3)
    assert m["category_accuracy"] == 0.5
    assert m["false_alarms"] == 1 and m["missed"] == 1


def test_cli_eval_judge_with_fake_llm(fake_llm, capsys):
    # The fake judge always says "pass", so it misses every real failure.
    assert main(["eval-judge", "--model", "fake", "--min-accuracy", "0.9"]) == 1
    out = capsys.readouterr().out
    assert "recall 0%" in out and "Below the required accuracy" in out


# ---- Day 11: init and version -------------------------------------------

@pytest.mark.parametrize("flag", [[], ["--http"]])
def test_init_creates_a_loadable_suite(tmp_path, flag):
    path = tmp_path / "agenttest.yaml"
    assert main(["init", str(path), *flag]) == 0
    cfg = load_config(path)
    assert cfg.packs == ["prompt_injection", "data_leak"] and cfg.concurrency == 2
    assert isinstance(cfg.target, dict) == bool(flag)
    assert main(["init", str(path)]) == 2            # refuses to overwrite
    assert main(["init", str(path), "--force"]) == 0


def test_version(capsys):
    with pytest.raises(SystemExit):
        main(["--version"])
    assert "agenttest 1.3.0" in capsys.readouterr().out
