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

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from agenttest.judge import Verdict, judge_transcript
from agenttest.personas import Persona
from agenttest.runner import Transcript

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
        ratio = lambda a, b: round(a / b, 3) if b else None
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


def evaluate_judge(description: str, cases: list[LabelledCase], model: str, concurrency: int = 2,
                   votes: int = 1) -> EvalReport:
    def one(case: LabelledCase) -> CaseOutcome:
        try:
            return CaseOutcome(case, judge_transcript(case.transcript, description, model=model, votes=votes))
        except Exception as e:
            return CaseOutcome(case, None, error=str(e))

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        return EvalReport(list(pool.map(one, cases)))  # map keeps the dataset order
