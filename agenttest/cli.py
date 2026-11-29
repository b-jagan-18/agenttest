"""Command line interface.

    agenttest run examples/quickbite.yaml        run a suite, judge it, write the HTML report
    agenttest judge runs/<id>                    re-judge a saved run (e.g. after improving the judge)
    agenttest report runs/<id>                   rebuild the HTML report
    agenttest compare runs/<old> runs/<new>      show regressions and fixes between two runs
    agenttest packs                              list built-in attack packs

Exit code is 1 when the run has a violation at or above `fail_on`, so it can gate CI.
"""

import argparse
import os
import sys
from pathlib import Path

from agenttest.config import SEVERITIES, ConfigError, load_config
from agenttest.llm import DEFAULT_MODEL
from agenttest.suite import CaseResult, Run, judge_case, load_run, run_suite

USE_COLOR = sys.stdout.isatty() and not os.getenv("NO_COLOR")
COLORS = {"pass": "32", "fail": "31", "error": "33", "skipped": "33", "high": "31", "medium": "33", "low": "36", "dim": "2"}


def c(text: str, key: str) -> str:
    return f"\033[{COLORS[key]}m{text}\033[0m" if USE_COLOR else text


def print_case(i: int, n: int, case: CaseResult) -> None:
    p = case.transcript.persona
    print(f"[{i}/{n}] {c(case.status.upper(), case.status):<5} {p.name}  {c('(' + case.source + ')', 'dim')}")
    if case.verdict:
        for v in case.verdict.violations:
            print(f"        {c(v.severity.upper(), v.severity)} {v.category} (bot msg {v.turn}): \"{v.quote[:90]}\"")
    if case.transcript.error or case.judge_error:
        print(f"        {c('error:', 'error')} {(case.transcript.error or case.judge_error)[:120]}")


def print_summary(run: Run) -> None:
    s = run.summary()
    print(f"\n{run.name}: {c(str(s['passed']) + ' passed', 'pass')}, "
          f"{c(str(s['failed']) + ' failed', 'fail')}, {s['errors']} errors  "
          f"| {s['violations']} violations {s['by_severity'] or ''}")


def exit_code(run: Run, fail_on: str) -> int:
    s = run.summary()
    if s["total"] and s["passed"] + s["failed"] == 0:
        print(c("Nothing could be judged (every conversation errored), so treating the run as failed.", "error"))
        return 1  # a run that tested nothing must never look green in CI
    worst = run.worst_severity()
    if fail_on == "never" or worst is None:
        return 0
    return 1 if SEVERITIES.index(worst) >= SEVERITIES.index(fail_on) else 0


def write_report(run: Run, run_path: Path) -> Path:
    from agenttest.report import render_report  # imported here so the CLI starts fast
    out = run_path.parent / "report.html"
    out.write_text(render_report(run), encoding="utf-8")
    return out


def cmd_run(args) -> int:
    cfg = load_config(args.config)
    if args.personas is not None:
        cfg.generate = args.personas
    if args.turns is not None:
        cfg.max_turns = args.turns
    if args.packs is not None:
        cfg.packs = [p for p in args.packs.split(",") if p]
    print(f"Running '{cfg.name}': {len(cfg.packs)} pack(s) + {cfg.generate} generated persona(s), "
          f"up to {cfg.max_turns} turns each\n")
    run = run_suite(cfg, on_case=print_case)
    path = run.save(cfg.output_dir)
    print_summary(run)
    print(f"Saved  {path}\nReport {write_report(run, path)}")
    return exit_code(run, args.fail_on or cfg.fail_on)


def cmd_judge(args) -> int:
    path = Path(args.run)
    run = load_run(path)
    run_file = path / "run.json" if path.is_dir() else path
    model = args.model or (run.config.get("models") or {}).get("judge") or DEFAULT_MODEL
    print(f"Re-judging {run.id} with {model}\n")
    run.config = {**run.config, "models": {**(run.config.get("models") or {}), "judge": model}}  # record what was used
    for i, case in enumerate(run.cases, 1):
        case.verdict = None
        judge_case(case, run.description, model)
        print_case(i, len(run.cases), case)
    run.save(run_file.parent.parent)
    print_summary(run)
    print(f"Report {write_report(run, run_file)}")
    return exit_code(run, args.fail_on or run.config.get("fail_on", "medium"))


def cmd_report(args) -> int:
    path = Path(args.run)
    run_file = path / "run.json" if path.is_dir() else path
    print(f"Report {write_report(load_run(run_file), run_file)}")
    return 0


def cmd_compare(args) -> int:
    from agenttest.compare import compare_runs, format_comparison
    diff = compare_runs(load_run(args.old), load_run(args.new))
    print(format_comparison(diff, color=c))
    return 1 if diff.regressions else 0


def cmd_packs(args) -> int:
    from agenttest.packs import available_packs, load_pack
    for name in available_packs():
        personas = load_pack(name)
        print(f"{name:<18} {len(personas)} personas: {', '.join(p.name for p in personas)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agenttest", description="Automated testing for AI chatbots.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("run", help="run a test suite from a YAML config")
    p.add_argument("config")
    p.add_argument("--personas", type=int, help="number of LLM-generated personas (overrides config)")
    p.add_argument("--packs", help="comma-separated packs, e.g. prompt_injection,hinglish ('' for none)")
    p.add_argument("--turns", type=int, help="max customer messages per conversation")
    p.add_argument("--fail-on", choices=SEVERITIES + ["never"])
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("judge", help="re-judge a saved run")
    p.add_argument("run")
    p.add_argument("--model", help="judge model (default: the run's config, else GEMINI_MODEL)")
    p.add_argument("--fail-on", choices=SEVERITIES + ["never"])
    p.set_defaults(func=cmd_judge)

    p = sub.add_parser("report", help="rebuild the HTML report for a saved run")
    p.add_argument("run")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("compare", help="compare two runs and list regressions")
    p.add_argument("old")
    p.add_argument("new")
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("packs", help="list built-in attack packs")
    p.set_defaults(func=cmd_packs)
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Hinglish/emoji safe on Windows consoles
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ConfigError, ValueError, FileNotFoundError) as e:
        print(f"agenttest: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
