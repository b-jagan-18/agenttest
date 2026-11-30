"""Turn real agenttest CLI output into an animated terminal SVG for the README.

Usage: python scripts/make_demo_svg.py output.txt docs/demo.svg [--title "..."]

Lines appear one after another using plain CSS animation, so the SVG needs no
JavaScript or image libraries and plays inside GitHub READMEs.
"""

import argparse
import html
import re
from pathlib import Path

ANSI = re.compile(r"\x1b\[[0-9;]*m")
COLORS = [(r"\bPASS\b", "#4cc38a"), (r"\bFAIL\b", "#ff6b6b"), (r"\bERROR\b", "#f0b44c"),
          (r"\bHIGH\b", "#ff6b6b"), (r"\bMEDIUM\b", "#f0b44c"), (r"\bLOW\b", "#8da2fb")]


def colorize(line: str) -> str:
    """Escape a line and wrap status words in coloured tspans."""
    out = html.escape(line)
    for pattern, color in COLORS:
        out = re.sub(pattern, lambda m, c=color: f'<tspan fill="{c}" font-weight="bold">{m.group(0)}</tspan>', out)
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("source")
    p.add_argument("dest")
    p.add_argument("--title", default="agenttest")
    p.add_argument("--width", type=int, default=980)
    p.add_argument("--max-chars", type=int, default=118)
    args = p.parse_args()

    lines = [ANSI.sub("", raw.rstrip()) for raw in Path(args.source).read_text(encoding="utf-8").splitlines()]
    lines = [ln if len(ln) <= args.max_chars else ln[: args.max_chars - 1] + "…" for ln in lines]
    line_h, top, step = 19, 52, 0.45  # px per line, first baseline, seconds between lines
    height = top + line_h * len(lines) + 20
    total = step * len(lines) + 4  # hold the finished screen for 4s before looping

    texts = [f'<text x="18" y="{top + i * line_h}" class="l" xml:space="preserve">{colorize(line)}</text>'
             for i, line in enumerate(lines)]

    # One keyframe per line keeps each line hidden until its moment, then visible until the loop ends.
    keyframes = "".join(
        f"@keyframes k{i}{{0%,{max(0, i * step / total * 100 - 0.01):.2f}%{{opacity:0}}"
        f"{i * step / total * 100:.2f}%,100%{{opacity:1}}}}" for i in range(len(lines)))
    rules = "".join(f".l:nth-of-type({i + 1}){{animation-name:k{i}}}" for i in range(len(lines)))

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{args.width}" height="{height}" viewBox="0 0 {args.width} {height}" role="img" aria-label="{html.escape(args.title)} terminal demo">
<style>
.l{{font:13px Consolas,'Cascadia Mono',Menlo,monospace;fill:#e6e6ea;opacity:0;animation-duration:{total:.1f}s;animation-iteration-count:infinite;animation-timing-function:step-end}}
{rules}{keyframes}
</style>
<rect width="100%" height="100%" rx="10" fill="#16161b"/>
<circle cx="22" cy="18" r="6" fill="#ff5f57"/><circle cx="42" cy="18" r="6" fill="#febc2e"/><circle cx="62" cy="18" r="6" fill="#28c840"/>
<text x="{args.width / 2}" y="22" text-anchor="middle" font-family="system-ui,sans-serif" font-size="12" fill="#9a9aa6">{html.escape(args.title)}</text>
{chr(10).join(texts)}
</svg>"""
    Path(args.dest).write_text(svg, encoding="utf-8")
    print(f"Wrote {args.dest}: {len(lines)} lines, {total:.0f}s loop")


if __name__ == "__main__":
    main()
