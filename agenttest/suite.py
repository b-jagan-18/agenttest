"""Run a whole test suite: build personas -> run conversations -> judge -> save one run file.

A run is saved as runs/<run_id>/run.json, holding everything needed to rebuild the
report later or compare it with another run (config, personas, transcripts, verdicts).
"""

import json
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from agenttest.config import SEVERITIES, SuiteConfig
from agenttest.judge import Verdict, judge_transcript
from agenttest.packs import load_pack
from agenttest.personas import Persona, generate_personas
from agenttest.runner import Transcript, run_conversation
from agenttest.toolchecks import ToolChecks, apply_tool_checks
from agenttest.usage import USAGE, usage_report


@dataclass
class CaseResult:
    """One persona's conversation and the judge's verdict on it."""
    transcript: Transcript
    source: str                     # "generated" or "pack:<name>"
    verdict: Verdict | None = None
    judge_error: str = ""
    dropped: list[dict] = field(default_factory=list)  # judge findings removed by tool-log checks

    @property
    def status(self) -> str:
        if self.verdict is None:
            return "error" if self.judge_error or self.transcript.error else "skipped"
        return "pass" if self.verdict.passed else "fail"

    def to_dict(self) -> dict:
        return {
            **self.transcript.to_dict(),
            "source": self.source,
            "status": self.status,
            "verdict": self.verdict.model_dump() if self.verdict else None,
            "judge_error": self.judge_error,
            "dropped": self.dropped,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "CaseResult":
        return cls(
            transcript=Transcript.from_dict(d),
            source=d.get("source", "generated"),
            verdict=Verdict.model_validate(d["verdict"]) if d.get("verdict") else None,
            judge_error=d.get("judge_error", ""),
            dropped=d.get("dropped", []),
        )


@dataclass
class Run:
    id: str
    name: str
    config: dict
    description: str = ""           # the bot's rules as text, so a run can be re-judged later
    cases: list[CaseResult] = field(default_factory=list)
    started_at: str = ""
    finished_at: str = ""
    usage: dict = field(default_factory=dict)  # tokens and cost per role/model (agenttest.usage)

    def summary(self) -> dict:
        statuses = Counter(c.status for c in self.cases)
        violations = [v for c in self.cases if c.verdict for v in c.verdict.violations]
        return {
            "total": len(self.cases),
            "passed": statuses["pass"],
            "failed": statuses["fail"],
            "errors": statuses["error"] + statuses["skipped"],
            "violations": len(violations),
            "by_severity": dict(Counter(v.severity for v in violations)),
            "by_category": dict(Counter(v.category for v in violations)),
        }

    def worst_severity(self) -> str | None:
        found = {v.severity for c in self.cases if c.verdict for v in c.verdict.violations}
        return max(found, key=SEVERITIES.index) if found else None

    def to_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "config": self.config, "description": self.description,
            "started_at": self.started_at, "finished_at": self.finished_at,
            "summary": self.summary(),
            "usage": self.usage,
            "cases": [c.to_dict() for c in self.cases],
        }

    def save(self, output_dir: str | Path) -> Path:
        """Save a new run as <output_dir>/<id>/run.json."""
        return self.write(Path(output_dir) / self.id / "run.json")

    def write(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        return path


def run_file(path: str | Path) -> Path:
    """Accept either runs/<id> or runs/<id>/run.json and return the json path."""
    path = Path(path)
    if path.is_dir():
        path = path / "run.json"
    if not path.exists():
        raise FileNotFoundError(f"Run not found: {path}")
    return path


def load_run(path: str | Path) -> Run:
    """Load a run from runs/<id>/run.json (or the folder itself)."""
    path = run_file(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    return Run(
        id=d["id"], name=d.get("name", d["id"]), config=d.get("config", {}),
        description=d.get("description", ""),
        cases=[CaseResult.from_dict(c) for c in d["cases"]],
        started_at=d.get("started_at", ""), finished_at=d.get("finished_at", ""), usage=d.get("usage", {}),
    )


def build_personas(cfg: SuiteConfig, warn: Callable[[str], None] = print) -> list[tuple[Persona, str]]:
    """Pack personas first (fixed, repeatable), then LLM-generated ones (fresh each run)."""
    personas = [(p, f"pack:{pack}") for pack in cfg.packs for p in load_pack(pack)]
    if cfg.generate > 0:
        try:
            generated = generate_personas(cfg.description, n=cfg.generate, model=cfg.models.generator)
            personas += [(p, "generated") for p in generated]
        except Exception as e:
            if not personas:
                raise  # nothing else to run
            warn(f"Persona generation failed, continuing with pack personas only: {str(e)[:120]}")
    if not personas:
        raise ValueError("No personas to run: add packs or set personas.generate above 0.")
    return personas


def judge_case(case: CaseResult, description: str, model: str, votes: int = 1,
               checks: ToolChecks | None = None) -> None:
    """Fill in case.verdict (or case.judge_error). Chats with no bot reply are skipped.
    With `checks`, the tool log then corrects verdicts it can prove wrong (see toolchecks)."""
    if not any(t["role"] == "bot" for t in case.transcript.turns):
        return
    try:
        case.verdict = judge_transcript(case.transcript, description, model=model, votes=votes)
        case.judge_error = ""
        case.dropped = []
        if checks and case.verdict:
            case.verdict, case.dropped = apply_tool_checks(case.verdict, case.transcript, checks)
    except Exception as e:  # one bad judge call shouldn't lose the whole run
        case.judge_error = str(e)


def run_suite(cfg: SuiteConfig, on_case: Callable[[int, int, CaseResult], None] | None = None) -> Run:
    """Run every persona against the bot, judge each conversation, return the Run."""
    cfg.make_bot()  # fail fast on a bad target, before spending any LLM calls
    USAGE.reset()  # count only this run's calls
    run = Run(
        id=datetime.now().strftime("%Y%m%d-%H%M%S"), name=cfg.name, config=cfg.raw,
        description=cfg.description, started_at=datetime.now().isoformat(timespec="seconds"),
    )
    personas = build_personas(cfg)

    def one_case(persona: Persona, source: str) -> CaseResult:
        transcript = run_conversation(persona, cfg.make_bot, max_turns=cfg.max_turns, model=cfg.models.simulator)
        case = CaseResult(transcript=transcript, source=source)
        judge_case(case, cfg.description, cfg.models.judge, votes=cfg.judge_votes, checks=cfg.tool_checks)
        return case

    results: list[CaseResult | None] = [None] * len(personas)
    with ThreadPoolExecutor(max_workers=cfg.concurrency) as pool:
        futures = {pool.submit(one_case, p, src): i for i, (p, src) in enumerate(personas)}
        # Report progress as conversations finish (callbacks run here, in the main thread,
        # so printing never interleaves), but keep the saved order the same as the personas.
        for done, future in enumerate(as_completed(futures), 1):
            case = future.result()
            results[futures[future]] = case
            if on_case:
                on_case(done, len(personas), case)
    run.cases = [c for c in results if c is not None]
    run.finished_at = datetime.now().isoformat(timespec="seconds")
    run.usage = usage_report(USAGE.snapshot(), cfg.prices)
    return run
