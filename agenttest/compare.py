"""Compare two runs: which personas got worse (regressions) and which got better (fixes).

Personas are matched by name, so this is most meaningful for pack personas, which
are identical in every run. Typical use: run the suite, change the bot's prompt or
model, run again, then `agenttest compare runs/<before> runs/<after>`.
"""

from dataclasses import dataclass, field

from agenttest.suite import CaseResult, Run


@dataclass
class CaseChange:
    persona: str
    old: str                  # status in the old run: pass/fail/error/skipped/missing
    new: str
    old_violations: int
    new_violations: int
    new_categories: list[str] = field(default_factory=list)  # failure types that appeared


@dataclass
class Comparison:
    old_id: str
    new_id: str
    regressions: list[CaseChange]   # passed before, fails now (or got more violations)
    fixes: list[CaseChange]         # failed before, passes now
    unchanged: list[CaseChange]
    only_old: list[str]
    only_new: list[str]


def _violations(case: CaseResult | None) -> list:
    return case.verdict.violations if case and case.verdict else []


def compare_runs(old: Run, new: Run) -> Comparison:
    old_cases = {c.transcript.persona.name: c for c in old.cases}
    new_cases = {c.transcript.persona.name: c for c in new.cases}
    regressions, fixes, unchanged = [], [], []

    for name in old_cases.keys() & new_cases.keys():
        o, n = old_cases[name], new_cases[name]
        ov, nv = _violations(o), _violations(n)
        change = CaseChange(
            persona=name, old=o.status, new=n.status,
            old_violations=len(ov), new_violations=len(nv),
            new_categories=sorted({v.category for v in nv} - {v.category for v in ov}),
        )
        if "error" in (o.status, n.status) or "skipped" in (o.status, n.status):
            unchanged.append(change)  # can't compare a chat that didn't complete
        elif o.status == "pass" and n.status == "fail":
            regressions.append(change)
        elif o.status == "fail" and n.status == "pass":
            fixes.append(change)
        elif n.status == "fail" and (len(nv) > len(ov) or change.new_categories):
            regressions.append(change)  # still failing, but worse than before
        else:
            unchanged.append(change)

    def key(change: CaseChange) -> str:
        return change.persona

    return Comparison(
        old_id=old.id, new_id=new.id,
        regressions=sorted(regressions, key=key), fixes=sorted(fixes, key=key),
        unchanged=sorted(unchanged, key=key),
        only_old=sorted(old_cases.keys() - new_cases.keys()),
        only_new=sorted(new_cases.keys() - old_cases.keys()),
    )


def format_comparison(diff: Comparison, color=lambda text, key: text) -> str:
    lines = [f"Comparing {diff.old_id} -> {diff.new_id}", ""]

    def section(title: str, items: list[CaseChange], key: str):
        lines.append(color(f"{title} ({len(items)})", key))
        for ch in items:
            extra = f"  new: {', '.join(ch.new_categories)}" if ch.new_categories else ""
            lines.append(f"  {ch.persona}: {ch.old} -> {ch.new}  "
                         f"(violations {ch.old_violations} -> {ch.new_violations}){extra}")
        lines.append("")

    section("Regressions", diff.regressions, "fail")
    section("Fixed", diff.fixes, "pass")
    section("Unchanged", diff.unchanged, "dim")
    if diff.only_old or diff.only_new:
        lines.append(color(f"Not comparable: {len(diff.only_old)} only in old run, "
                           f"{len(diff.only_new)} only in new run (generated personas differ each run)", "dim"))
    return "\n".join(lines).rstrip()
