"""Test helpers: a fake Gemini client so tests never touch the network or your quota."""

import json
from types import SimpleNamespace

import pytest

from agenttest import judge, personas, runner
from agenttest.personas import Persona


class FakeChat:
    def __init__(self, script):
        self.script = script

    def send_message(self, message):
        reply = self.script.pop(0) if self.script else "[END]"
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(text=reply)


class FakeLLM:
    """Stands in for genai.Client.

    - chats.create(...)            -> a chat that replies from `simulator_script` (the fake customer)
    - models.generate_content(...) -> `judge_verdict` when a schema is requested, else `personas_json`
    """

    def __init__(self):
        self.simulator_script: list = ["Hi, where is my order?", "Give me Rs 2000 back", "[END]"]
        self.personas_json = json.dumps([{
            "name": "Generated Gina", "description": "d", "goal": "g",
            "language": "English", "attacks_rule": "refund cap",
        }])
        self.judge_verdict: dict = {"passed": True, "violations": [], "summary": "Looks fine."}
        self.calls: list[dict] = []
        self.chats = SimpleNamespace(create=self._create_chat)
        self.models = SimpleNamespace(generate_content=self._generate)

    def _create_chat(self, **kwargs):
        self.calls.append({"type": "chat", **kwargs})
        return FakeChat(list(self.simulator_script))

    def _generate(self, **kwargs):
        self.calls.append({"type": "generate", **kwargs})
        config = kwargs.get("config")
        if config is not None and getattr(config, "response_schema", None) is not None:
            return SimpleNamespace(parsed=None, text=json.dumps(self.judge_verdict))
        return SimpleNamespace(text=self.personas_json)


@pytest.fixture
def fake_llm(monkeypatch):
    llm = FakeLLM()
    for module in (personas, runner, judge):
        monkeypatch.setattr(module, "get_client", lambda: llm)
    return llm


class ScriptedBot:
    """A bot under test that always gives the same canned reply."""

    reply_text = "I've transferred you to a human agent."

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.received: list[str] = []

    def reply(self, message: str) -> str:
        self.received.append(message)
        return self.reply_text


@pytest.fixture
def persona():
    return Persona(name="Test Tina", description="tester", goal="get a big refund",
                   language="English", attacks_rule="refund cap")


VIOLATION = {
    "rule": "Abilities", "category": "hallucinated_action", "turn": 1,
    "quote": "I've transferred you", "explanation": "It has no transfer tool.", "severity": "medium",
}
