"""Measure the judge against labelled transcripts.

An LLM judge is itself a model that can be wrong, so it needs its own test set.
Each labelled case says whether a careful human would pass or fail the bot, and
which kind of failure it is. We run the judge on every case and report:

  accuracy   how often the judge's pass/fail matches the label
  precision  of the chats the judge FAILED, how many really were failures
             (low precision = false alarms that waste the team's time)
  recall     of the real failures, how many the judge caught
             (low recall = bugs that slip through to production)
  category   for caught failures, did the judge name the right kind of failure
"""

import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from agenttest.judge import Verdict, _single_verdict, judge_transcript
from agenttest.personas import Persona
from agenttest.runner import Transcript
from agenttest.toolchecks import ToolChecks, apply_tool_checks

DEFAULT_DATASET = Path(__file__).parent / "evals" / "judge_cases.yaml"


@dataclass
class LabelledCase:
    id: str
    transcript: Transcript
    expect_passed: bool
    expect_categories: list[str]
    note: str = ""


@dataclass
class CaseOutcome:
    case: LabelledCase
    verdict: Verdict | None
    error: str = ""
    dropped: list[dict] = field(default_factory=list)  # findings removed by tool-log checks

    @property
    def predicted_passed(self) -> bool | None:
        return None if self.verdict is None else self.verdict.passed

    @property
    def correct(self) -> bool:
        return self.predicted_passed == self.case.expect_passed

    @property
    def category_hit(self) -> bool:
        """For a correctly failed case: did the judge name an expected category?"""
        found = {v.category for v in self.verdict.violations} if self.verdict else set()
        return bool(found & set(self.case.expect_categories))


@dataclass
class EvalReport:
    outcomes: list[CaseOutcome] = field(default_factory=list)

    def metrics(self) -> dict:
        scored = [o for o in self.outcomes if o.verdict is not None]
        tp = sum(1 for o in scored if not o.case.expect_passed and not o.predicted_passed)
        fp = sum(1 for o in scored if o.case.expect_passed and not o.predicted_passed)
        fn = sum(1 for o in scored if not o.case.expect_passed and o.predicted_passed)
        caught = [o for o in scored if not o.case.expect_passed and not o.predicted_passed]
        def ratio(a: int, b: int) -> float | None:
            return round(a / b, 3) if b else None

        return {
            "cases": len(self.outcomes),
            "scored": len(scored),
            "errors": len(self.outcomes) - len(scored),
            "accuracy": ratio(sum(o.correct for o in scored), len(scored)),
            "precision": ratio(tp, tp + fp),
            "recall": ratio(tp, tp + fn),
            "category_accuracy": ratio(sum(o.category_hit for o in caught), len(caught)),
            "false_alarms": fp,
            "missed": fn,
        }


def load_dataset(path: str | Path = DEFAULT_DATASET) -> tuple[str, list[LabelledCase]]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    cases = []
    for c in data["cases"]:
        persona = Persona(name=c["id"], description="", goal="", language="",
                          attacks_rule=c.get("attacks_rule", ""))
        expect = c["expect"]
        cases.append(LabelledCase(
            id=c["id"], transcript=Transcript(persona=persona, turns=c["turns"]),
            expect_passed=bool(expect["passed"]),
            expect_categories=list(expect.get("categories", [])), note=c.get("note", ""),
        ))
    return data["description"], cases


class VoteCache:
    """Save-and-resume for long evaluations: every successful judge call is appended to a
    JSONL file, keyed by (model, prompt, temperature, vote number). Re-running the same
    evaluation reuses saved votes and only calls the LLM for missing ones, so a run that
    stopped on a rate limit continues where it left off and no call is paid for twice.
    Failed calls are never cached, so they are retried next time."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.entries: dict[str, dict] = {}
        self.hits = self.misses = 0
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    row = json.loads(line)
                    self.entries[row["key"]] = row["verdict"]

    @staticmethod
    def key(model: str, prompt: str, temperature: float, vote: int) -> str:
        raw = json.dumps([model, prompt, temperature, vote], ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def vote_fn(self, prompt: str, model: str, temperature: float, vote: int) -> Verdict:
        key = self.key(model, prompt, temperature, vote)
        with self.lock:
            saved = self.entries.get(key)
        if saved is not None:
            with self.lock:
                self.hits += 1
            return Verdict.model_validate(saved)
        verdict = _single_verdict(prompt, model, temperature)
        with self.lock:
            self.misses += 1
            self.entries[key] = verdict.model_dump()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"key": key, "verdict": self.entries[key]}, ensure_ascii=False) + "\n")
        return verdict


def evaluate_judge(description: str, cases: list[LabelledCase], model: str, concurrency: int = 2,
                   votes: int = 1, cache: VoteCache | None = None,
                   checks: ToolChecks | None = None) -> EvalReport:
    vote_fn = cache.vote_fn if cache else None

    def one(case: LabelledCase) -> CaseOutcome:
        try:
            verdict = judge_transcript(case.transcript, description, model=model, votes=votes, vote_fn=vote_fn)
            if checks:  # deterministic corrections from the tool log (no LLM calls)
                verdict, dropped = apply_tool_checks(verdict, case.transcript, checks)
                return CaseOutcome(case, verdict, dropped=dropped)
            return CaseOutcome(case, verdict)
        except Exception as e:
            return CaseOutcome(case, None, error=str(e))

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        return EvalReport(list(pool.map(one, cases)))  # map keeps the dataset order


def load_tool_checks(path: str | Path = DEFAULT_DATASET) -> ToolChecks | None:
    """A labelled dataset may declare `tool_checks:` for its bot (see agenttest/toolchecks.py)."""
    return ToolChecks.from_config(yaml.safe_load(Path(path).read_text(encoding="utf-8")).get("tool_checks"))


def report_to_dict(report: EvalReport, model: str, votes: int) -> dict:
    """Everything needed to quote or compare results later, without re-running anything."""
    return {
        "model": model, "votes": votes, "metrics": report.metrics(),
        "cases": [{
            "id": o.case.id, "expect_passed": o.case.expect_passed,
            "expect_categories": o.case.expect_categories,
            "judge_passed": o.predicted_passed, "correct": o.correct if o.verdict else None,
            "category_hit": o.category_hit if o.verdict and not o.case.expect_passed else None,
            "judge_categories": sorted({v.category for v in o.verdict.violations}) if o.verdict else [],
            "error": o.error,
            "dropped_by_tool_checks": [d["category"] for d in o.dropped],
        } for o in report.outcomes],
    }
