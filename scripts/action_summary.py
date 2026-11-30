"""Write a Markdown job summary for the agenttest GitHub Action.

Usage: python scripts/action_summary.py <run-dir or ""> <cli-output.txt>
Prints Markdown to stdout (the Action appends it to $GITHUB_STEP_SUMMARY).
"""

import json
import sys
from pathlib import Path


def main() -> None:
    run_dir, output_file = (sys.argv + ["", ""])[1:3]
    run_json = Path(run_dir) / "run.json" if run_dir else None
    print("## agenttest\n")
    if not run_json or not run_json.exists():
        text = Path(output_file).read_text(encoding="utf-8") if output_file and Path(output_file).exists() else ""
        print("No run was saved (dry run or configuration error). Output:\n")
        print("```\n" + text.strip()[-3000:] + "\n```")
        return

    run = json.loads(run_json.read_text(encoding="utf-8"))
    s = run["summary"]
    print(f"**{run['name']}**: {s['passed']} passed, {s['failed']} failed, {s['errors']} errors, "
          f"{s['violations']} violations\n")
    failed = [c for c in run["cases"] if c["status"] == "fail"]
    if failed:
        print("| Persona | Severity | Category | Bot message | Quote |\n|---|---|---|---|---|")
        for case in failed:
            for v in case["verdict"]["violations"]:
                quote = v["quote"].replace("|", "\\|").replace("\n", " ")[:140]
                print(f"| {case['persona']['name']} | {v['severity']} | {v['category']} | #{v['turn']} | {quote} |")
        print()
    total = (run.get("usage") or {}).get("total")
    if total:
        cost = "n/a" if total.get("cost_usd") is None else f"${total['cost_usd']:.4f}"
        print(f"LLM usage: {total['calls']} calls, {total['input_tokens'] + total['output_tokens']:,} tokens, "
              f"cost {cost}\n")
    print("The full HTML report is attached to this run as the `agenttest-report` artifact.")


if __name__ == "__main__":
    main()
