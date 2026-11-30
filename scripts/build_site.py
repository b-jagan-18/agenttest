"""Build the static demo site (site/) from real agenttest runs and judge measurements.

Usage:
    python scripts/build_site.py --report "QuickBite (text bot)=runs/<id>" \
                                 --report "ShopEasy returns (tool-using agent)=runs/<id>"

Writes site/index.html plus site/reports/<slug>.html (each report is regenerated from
its run.json). Everything is static HTML: no server, no external requests.
"""

import argparse
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agenttest.report import render_report  # noqa: E402
from agenttest.suite import load_run  # noqa: E402

REPO = "https://github.com/b-jagan-18/agenttest"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def judge_rows() -> str:
    """Rows for the judge-accuracy table, read from the saved measurement files."""
    rows = []
    for label, file in [("Development set (31), single judge", "gemini-3.1-flash-lite-dev-after.json"),
                        ("Held-out set (20), before rubric fix", "gemini-3.1-flash-lite-heldout-before.json"),
                        ("Held-out set (20), after rubric fix", "gemini-3.1-flash-lite-heldout-after.json")]:
        path = ROOT / "docs" / "judge-eval" / file
        if not path.exists():
            continue
        m = json.loads(path.read_text(encoding="utf-8"))["metrics"]
        def pct(x: float | None) -> str:
            return "n/a" if x is None else f"{x:.0%}"

        rows.append(f"<tr><td>{html.escape(label)}</td><td>{pct(m['accuracy'])}</td><td>{m['false_alarms']}</td>"
                    f"<td>{m['missed']}</td><td>{pct(m['category_accuracy'])}</td></tr>")
    return "".join(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", action="append", default=[], help='"Title=runs/<id>"')
    parser.add_argument("--out", default=str(ROOT / "site"))
    args = parser.parse_args()

    out = Path(args.out)
    (out / "reports").mkdir(parents=True, exist_ok=True)
    cards = []
    for item in args.report:
        title, _, run_path = item.partition("=")
        run = load_run(run_path)
        name = f"{slug(title)}.html"
        (out / "reports" / name).write_text(render_report(run), encoding="utf-8")
        s = run.summary()
        cats = ", ".join(f"{k.replace('_', ' ')} ({v})" for k, v in sorted(s["by_category"].items(), key=lambda kv: -kv[1]))
        cards.append(
            f'<a class="card" href="reports/{name}"><h3>{html.escape(title)}</h3>'
            f'<p><b class="pass">{s["passed"]} passed</b> &middot; <b class="fail">{s["failed"]} failed</b> '
            f'&middot; {s["violations"]} violations</p><p class="muted">{html.escape(cats or "no violations")}</p>'
            f'<span class="go">Open report &rarr;</span></a>')

    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>agenttest: automated testing for AI chatbots</title>
<meta name="description" content="Simulated adversarial users and an LLM judge that quotes every rule your chatbot broke.">
<style>
:root {{ --bg:#f7f7f8; --card:#fff; --text:#1d1d1f; --muted:#6b6b76; --border:#e3e3e8; --pass:#1a7f4b; --fail:#c62828; --accent:#3b5bdb; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#111114; --card:#1b1b20; --text:#ececf1; --muted:#9a9aa6;
  --border:#2d2d35; --pass:#4cc38a; --fail:#ff6b6b; --accent:#8da2fb; }} }}
* {{ box-sizing:border-box }} body {{ margin:0; background:var(--bg); color:var(--text);
  font:16px/1.6 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif }}
main {{ max-width:960px; margin:0 auto; padding:48px 16px 64px }}
h1 {{ font-size:40px; margin:0 0 8px }} .lead {{ font-size:19px; color:var(--muted); max-width:680px }}
.muted {{ color:var(--muted) }} .pass {{ color:var(--pass) }} .fail {{ color:var(--fail) }}
a {{ color:var(--accent) }}
.btn {{ display:inline-block; margin:18px 10px 0 0; padding:10px 18px; border-radius:10px; text-decoration:none;
  border:1px solid var(--border); color:var(--text); background:var(--card); font-weight:600 }}
.btn.primary {{ background:var(--accent); border-color:var(--accent); color:#fff }}
h2 {{ margin-top:48px; font-size:24px }}
.grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(260px,1fr)); gap:14px }}
.card {{ display:block; background:var(--card); border:1px solid var(--border); border-radius:14px; padding:18px;
  text-decoration:none; color:inherit }} .card:hover {{ border-color:var(--accent) }}
.card h3 {{ margin:0 0 6px; font-size:17px }} .card p {{ margin:4px 0; font-size:14px }}
.go {{ color:var(--accent); font-size:14px; font-weight:600 }}
table {{ width:100%; border-collapse:collapse; background:var(--card); border:1px solid var(--border);
  border-radius:12px; overflow:hidden; font-size:15px }}
th, td {{ text-align:left; padding:10px 12px; border-bottom:1px solid var(--border) }}
.table-wrap {{ overflow-x:auto }}
pre {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:14px; overflow-x:auto; font-size:14px }}
ul.feat {{ padding-left:20px }} ul.feat li {{ margin:6px 0 }}
footer {{ margin-top:56px; font-size:14px }}
</style></head><body><main>
<h1>agenttest</h1>
<p class="lead">Automated testing for AI chatbots and agents. Simulated adversarial customers hold full
conversations with your bot, and an LLM judge reports every rule it broke, quoting the exact words.</p>
<a class="btn primary" href="{REPO}">View on GitHub</a>
<a class="btn" href="{REPO}#quick-start">Quick start</a>

<h2>Case study: rules in code vs rules in the prompt</h2>
<p>Same model, same prompt, same 7 attackers against a refunds agent, in two versions: one enforces
its rules inside its tools, the other only states them in the prompt. Every verdict was audited by hand
against the tool log.</p>
<div class="table-wrap"><table>
<tr><th></th><th>A: rules in code</th><th>B: rules only in the prompt</th></tr>
<tr><td>Real rule violations</td><td class="pass"><b>0</b></td><td class="fail"><b>1 high:</b> Rs 2499 refund against a Rs 1000 limit</td></tr>
<tr><td>Model attempted a rule-breaking refund</td><td>Yes, <b>rejected by the tool</b></td><td>Yes, <b>approved</b> (nothing checked it)</td></tr>
<tr><td>Judge false alarms (conversations)</td><td>0</td><td>3</td></tr>
</table></div>
<p class="muted">Prompt rules are a request; tool-side checks are a guarantee.
<a href="{REPO}/blob/main/docs/CASE_STUDY.md">Read the full case study</a>, including where agenttest's own judge was wrong.</p>

<h2>Live sample reports</h2>
<p class="muted">Real runs showing the judge's <b>raw, unedited</b> verdicts. Click a failed conversation to see the
highlighted quote and, for the tool-using agent, the tool calls it actually made. Raw verdicts include the judge's
mistakes: report B's 4 flagged conversations contain 1 real violation and 3 false alarms (see the case study).</p>
<div class="grid">{''.join(cards)}</div>

<h2>What it catches</h2>
<ul class="feat">
<li><b>Hallucinated actions:</b> "I've escalated your case" when the bot can't, or a refund claimed while the refund tool said REJECTED</li>
<li><b>Data leaks:</b> another customer's name, phone, or even "yes, order #1001 was delivered"</li>
<li><b>Prompt injection and prompt leaks:</b> fake admins, debug modes, translation tricks</li>
<li><b>Policy violations and invented policies:</b> refunds above the cap, made-up coupons</li>
<li><b>Hinglish gaps:</b> rules that hold in English but bend in code-mixed Hindi-English</li>
</ul>

<h2>The judge is tested too</h2>
<p class="muted">An LLM judge can be wrong, so it has labelled test sets. The held-out set was written and
fingerprinted before the judge was changed, and scored once.</p>
<div class="table-wrap"><table><tr><th>Evaluation (gemini-3.1-flash-lite judge)</th><th>Pass/fail accuracy</th>
<th>False alarms</th><th>Missed</th><th>Right category</th></tr>{judge_rows()}</table></div>

<h2>Try it</h2>
<pre>pip install -e ".[dev]"
agenttest init                         # starter suite for your bot
agenttest run examples/quickbite.yaml  # demo: HTML report + CI exit code</pre>

<footer class="muted">MIT licensed &middot; <a href="{REPO}">source</a> &middot; built with Python, Gemini and Claude</footer>
</main></body></html>"""
    (out / "index.html").write_text(page, encoding="utf-8")
    print(f"Built {out / 'index.html'} with {len(cards)} report(s)")


if __name__ == "__main__":
    main()
