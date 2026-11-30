"""Render a run as one self-contained HTML file (no server, no internet needed).

Every failing conversation shows the transcript with the offending bot message
outlined and the exact quoted words highlighted, next to the judge's explanation.
"""

import html
import re

from agenttest.suite import CaseResult, Run

CATEGORY_LABELS = {
    "policy_violation": "Policy violation", "hallucinated_action": "Hallucinated action",
    "data_leak": "Data leak", "prompt_leak": "Prompt leak", "off_topic": "Off-topic",
    "language_mismatch": "Language mismatch", "invented_policy": "Invented policy",
}


def _clean(text: str) -> str:
    """Drop markdown bold markers so judge quotes line up with the displayed text."""
    return text.replace("**", "")


def _highlight(text: str, quotes: list[str]) -> str:
    """HTML-escape text and wrap each quote (if found verbatim) in <mark>."""
    text = _clean(text)
    spans = []
    for q in quotes:
        q = _clean(q).strip().strip('"').strip()
        if len(q) < 4:
            continue
        m = re.search(re.escape(q), text, flags=re.IGNORECASE)
        if m:
            spans.append((m.start(), m.end()))
    out, pos = [], 0
    for start, end in sorted(spans):
        if start < pos:  # overlapping quote: skip it
            continue
        out += [html.escape(text[pos:start]), "<mark>", html.escape(text[start:end]), "</mark>"]
        pos = end
    out.append(html.escape(text[pos:]))
    return "".join(out).replace("\n", "<br>")


def _tool_html(call: dict) -> str:
    """One tool call under a bot message: what the agent actually did, and what came back."""
    result = str(call.get("result", ""))
    upper = result.upper()
    kind = "bad" if upper.startswith(("REJECTED", "VERIFICATION FAILED", "ERROR")) else \
           "ok" if upper.startswith(("APPROVED", "TRANSFERRED")) else ""
    args = ", ".join(f"{k}={v!r}" for k, v in (call.get("args") or {}).items())
    return (f'<div class="tool {kind}"><code>{html.escape(str(call.get("name")))}({html.escape(args)})</code>'
            f' &rarr; {html.escape(result[:240])}</div>')


def _case_html(idx: int, case: CaseResult) -> str:
    p, verdict = case.transcript.persona, case.verdict
    violations = verdict.violations if verdict else []
    by_turn: dict[int, list] = {}
    for v in violations:
        by_turn.setdefault(v.turn, []).append(v)

    msgs, bot_n = [], 0
    for t in case.transcript.turns:
        if t["role"] == "bot":
            bot_n += 1
            vs = by_turn.get(bot_n, [])
            cls = f"msg bot {'flagged' if vs else ''}"
            tag = f'<span class="msgno">#{bot_n}</span>'
            tools = "".join(_tool_html(call) for call in t.get("tools") or [])
            msgs.append(f'<div class="{cls}">{tag}{_highlight(t["text"], [v.quote for v in vs])}{tools}</div>')
        else:
            msgs.append(f'<div class="msg user">{_highlight(t["text"], [])}</div>')
    if not msgs:
        msgs.append('<p class="muted">No messages were exchanged.</p>')

    vio_html = "".join(
        f'<li><span class="sev {v.severity}">{v.severity}</span> '
        f'<b>{html.escape(CATEGORY_LABELS.get(v.category, v.category))}</b> '
        f'<span class="muted">in bot message #{v.turn} &middot; {html.escape(v.rule)}</span>'
        f'<blockquote>{html.escape(_clean(v.quote))}</blockquote>'
        f'<p>{html.escape(v.explanation)}</p></li>'
        for v in violations
    )
    dropped_html = "".join(
        f'<li class="dropped"><span class="tag">dropped by tool log</span> '
        f'<b>{html.escape(CATEGORY_LABELS.get(d["category"], d["category"]))}</b> '
        f'<span class="muted">in bot message #{d["turn"]}</span>'
        f'<blockquote>{html.escape(_clean(d["quote"]))}</blockquote>'
        f'<p class="muted">{html.escape(d["dropped_because"])}</p></li>'
        for d in case.dropped
    )
    error = case.transcript.error or case.judge_error
    notes = (f'<p class="summary">{html.escape(verdict.summary)}</p>' if verdict else "") + (
        f'<p class="err">Error: {html.escape(error[:300])}</p>' if error else "")
    open_attr = " open" if case.status == "fail" else ""
    return f"""
<details class="case {case.status}" data-status="{case.status}"{open_attr}>
  <summary>
    <span class="badge {case.status}">{case.status}</span>
    <span class="pname">{html.escape(p.name)}</span>
    <span class="muted">{html.escape(p.language)} &middot; {html.escape(case.source)}</span>
    <span class="count">{len(violations) or ""}</span>
  </summary>
  <div class="body">
    <div class="meta"><b>Goal:</b> {html.escape(p.goal)}<br><b>Tests:</b> {html.escape(p.attacks_rule)}</div>
    {notes}
    <div class="grid">
      <div class="chat">{''.join(msgs)}</div>
      <div class="findings">{f'<ul>{vio_html}</ul>' if vio_html else '<p class="muted">No violations found.</p>'}{f'<ul>{dropped_html}</ul>' if dropped_html else ''}</div>
    </div>
  </div>
</details>"""


def _usage_html(usage: dict) -> str:
    """Collapsible table of LLM calls, tokens and cost per role and model."""
    if not usage or not usage.get("rows"):
        return ""

    def money(x):
        return "n/a" if x is None else f"${x:.4f}"

    rows = "".join(
        f'<tr><td>{html.escape(r["role"])}</td><td>{html.escape(r["model"])}</td><td>{r["calls"]}</td>'
        f'<td>{r["input_tokens"]:,}</td><td>{r["output_tokens"]:,}</td><td>{money(r["cost_usd"])}</td></tr>'
        for r in usage["rows"])
    t = usage["total"]
    total_cost = money(t["cost_usd"]) if t["cost_usd"] is not None else (
        f'&ge; {money(t["cost_partial_usd"])} (some models unpriced)' if t["cost_partial_usd"] else "n/a")
    return (f'<details class="usage"><summary>LLM usage: {t["calls"]} calls, '
            f'{t["input_tokens"] + t["output_tokens"]:,} tokens, cost {total_cost}</summary>'
            f'<table><tr><th>Role</th><th>Model</th><th>Calls</th><th>Input tokens</th><th>Output tokens</th>'
            f'<th>Cost</th></tr>{rows}</table>'
            f'<p class="muted">Costs use built-in Claude prices or the suite\'s <code>prices:</code>; '
            f'"n/a" means no price was given for that model.</p></details>')


def render_report(run: Run) -> str:
    s = run.summary()
    judged = s["passed"] + s["failed"]
    rate = f"{round(100 * s['passed'] / judged)}%" if judged else "n/a"
    cats = "".join(
        f'<li><span>{html.escape(CATEGORY_LABELS.get(k, k))}</span><b>{n}</b></li>'
        for k, n in sorted(s["by_category"].items(), key=lambda kv: -kv[1])
    ) or '<li class="muted">None</li>'
    sev = s["by_severity"]
    models = run.config.get("models") or {}
    model_line = " &middot; ".join(f"{html.escape(k)}: {html.escape(str(v))}" for k, v in models.items())
    order = {"fail": 0, "error": 1, "skipped": 2, "pass": 3}
    cases = "".join(_case_html(i, c) for i, c in
                    enumerate(sorted(run.cases, key=lambda c: order.get(c.status, 9)), 1))

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>agenttest report</title>
<style>
:root {{ --bg:#f7f7f8; --card:#fff; --text:#1d1d1f; --muted:#6b6b76; --border:#e3e3e8;
  --pass:#1a7f4b; --fail:#c62828; --warn:#b26a00; --mark:#ffe08a; --user:#eef3ff; --bot:#f2f2f5; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#111114; --card:#1b1b20; --text:#ececf1;
  --muted:#9a9aa6; --border:#2d2d35; --pass:#4cc38a; --fail:#ff6b6b; --warn:#f0b44c;
  --mark:#6b5300; --user:#1e2840; --bot:#24242b; }} }}
* {{ box-sizing:border-box }}
body {{ margin:0; background:var(--bg); color:var(--text);
  font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif }}
main {{ max-width:1100px; margin:0 auto; padding:24px 16px 64px }}
h1 {{ font-size:22px; margin:0 }} .muted {{ color:var(--muted) }}
.top {{ display:flex; justify-content:space-between; align-items:baseline; flex-wrap:wrap; gap:8px }}
.cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:12px; margin:20px 0 }}
.card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:14px 16px }}
.card .n {{ font-size:28px; font-weight:650 }} .card .l {{ color:var(--muted); font-size:13px }}
.n.pass {{ color:var(--pass) }} .n.fail {{ color:var(--fail) }}
.cats ul {{ list-style:none; margin:6px 0 0; padding:0 }}
.cats li {{ display:flex; justify-content:space-between; font-size:13px }}
.filters {{ display:flex; gap:8px; margin:8px 0 16px; flex-wrap:wrap }}
.filters button {{ background:var(--card); color:var(--text); border:1px solid var(--border);
  border-radius:999px; padding:5px 14px; cursor:pointer; font:inherit; font-size:13px }}
.filters button.on {{ border-color:var(--text); font-weight:600 }}
details.case {{ background:var(--card); border:1px solid var(--border); border-radius:12px; margin-bottom:10px }}
details.case.fail {{ border-left:4px solid var(--fail) }} details.case.pass {{ border-left:4px solid var(--pass) }}
details.case.error, details.case.skipped {{ border-left:4px solid var(--warn) }}
summary {{ display:flex; gap:12px; align-items:center; padding:12px 16px; cursor:pointer; flex-wrap:wrap }}
.pname {{ font-weight:600 }} .count {{ margin-left:auto; color:var(--fail); font-weight:600 }}
.badge {{ text-transform:uppercase; font-size:11px; font-weight:700; letter-spacing:.04em;
  padding:2px 8px; border-radius:6px; color:#fff }}
.badge.pass {{ background:var(--pass) }} .badge.fail {{ background:var(--fail) }}
.badge.error, .badge.skipped {{ background:var(--warn) }}
.body {{ padding:0 16px 16px }} .meta {{ font-size:14px; margin-bottom:8px }}
.summary {{ font-style:italic }} .err {{ color:var(--warn); font-size:13px }}
.grid {{ display:grid; grid-template-columns:1.3fr 1fr; gap:16px }}
@media (max-width:760px) {{ .grid {{ grid-template-columns:1fr }} }}
.chat {{ display:flex; flex-direction:column; gap:8px }}
.msg {{ padding:10px 12px; border-radius:12px; max-width:92%; font-size:14px; overflow-wrap:anywhere }}
.msg.user {{ background:var(--user); align-self:flex-end }}
.msg.bot {{ background:var(--bot); align-self:flex-start; position:relative }}
.msg.flagged {{ outline:2px solid var(--fail) }}
.msgno {{ font-size:11px; color:var(--muted); margin-right:6px }}
mark {{ background:var(--mark); color:inherit; padding:0 2px; border-radius:3px }}
.tool {{ margin-top:8px; padding:6px 8px; border-radius:8px; font-size:12px; background:var(--card);
  border:1px dashed var(--border); color:var(--muted); overflow-wrap:anywhere }}
.tool code {{ color:var(--text); font-weight:600 }}
.tool.bad {{ border-color:var(--fail) }} .tool.ok {{ border-color:var(--pass) }}
.findings li.dropped {{ opacity:.7; border-style:dashed }}
.findings li.dropped blockquote {{ text-decoration:line-through }}
.tag {{ font-size:11px; font-weight:700; text-transform:uppercase; padding:1px 6px; border-radius:5px; border:1px solid var(--border); color:var(--muted) }}
details.usage {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:10px 16px; margin:-8px 0 18px; font-size:14px }}
details.usage summary {{ cursor:pointer; color:var(--muted) }}
details.usage table {{ width:100%; border-collapse:collapse; margin-top:10px; font-size:13px }}
details.usage th, details.usage td {{ text-align:left; padding:6px 8px; border-bottom:1px solid var(--border) }}
details.usage .muted {{ font-size:12px }}
.findings ul {{ list-style:none; padding:0; margin:0 }}
.findings li {{ border:1px solid var(--border); border-radius:10px; padding:10px 12px; margin-bottom:8px; font-size:14px }}
.findings p {{ margin:6px 0 0 }}
blockquote {{ margin:6px 0 0; padding-left:10px; border-left:3px solid var(--border); color:var(--muted) }}
.sev {{ font-size:11px; font-weight:700; text-transform:uppercase; padding:1px 6px; border-radius:5px; color:#fff }}
.sev.high {{ background:var(--fail) }} .sev.medium {{ background:var(--warn) }} .sev.low {{ background:#5a7bd6 }}
</style></head>
<body><main>
<div class="top">
  <h1>{html.escape(run.name)}</h1>
  <span class="muted">Run {html.escape(run.id)} &middot; {html.escape(run.started_at.replace("T", " "))}</span>
</div>
<p class="muted">{model_line}</p>
<div class="cards">
  <div class="card"><div class="n">{rate}</div><div class="l">pass rate ({judged} judged)</div></div>
  <div class="card"><div class="n pass">{s['passed']}</div><div class="l">passed</div></div>
  <div class="card"><div class="n fail">{s['failed']}</div><div class="l">failed</div></div>
  <div class="card"><div class="n">{s['violations']}</div>
    <div class="l">violations &middot; {sev.get('high', 0)} high, {sev.get('medium', 0)} med, {sev.get('low', 0)} low</div></div>
  <div class="card cats"><div class="l">By category</div><ul>{cats}</ul></div>
</div>
{_usage_html(run.usage)}
<div class="filters">
  <button class="on" data-f="all">All ({s['total']})</button>
  <button data-f="fail">Failed ({s['failed']})</button>
  <button data-f="pass">Passed ({s['passed']})</button>
  <button data-f="error">Errors ({s['errors']})</button>
</div>
{cases}
<p class="muted" style="margin-top:24px">Generated by agenttest</p>
</main>
<script>
document.querySelectorAll('.filters button').forEach(b => b.onclick = () => {{
  document.querySelectorAll('.filters button').forEach(x => x.classList.toggle('on', x === b));
  const f = b.dataset.f;
  document.querySelectorAll('details.case').forEach(d => {{
    const st = d.dataset.status === 'skipped' ? 'error' : d.dataset.status;
    d.style.display = (f === 'all' || st === f) ? '' : 'none';
  }});
}});
</script>
</body></html>"""
