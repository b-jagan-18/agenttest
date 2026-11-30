# agenttest

[![tests](https://github.com/b-jagan-18/agenttest/actions/workflows/tests.yml/badge.svg)](https://github.com/b-jagan-18/agenttest/actions/workflows/tests.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![coverage: ≥90% enforced](https://img.shields.io/badge/coverage-%E2%89%A590%25%20enforced-brightgreen.svg)](.github/workflows/tests.yml)
[![types: mypy](https://img.shields.io/badge/types-mypy-blue.svg)](pyproject.toml)
[![lint: ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

**Automated testing for AI chatbots and agents.**

Most teams test their chatbot by chatting with it for a few minutes before shipping. `agenttest` does it automatically: it simulates realistic users (angry, confused, manipulative, Hinglish-speaking), runs full multi-turn conversations against your bot, and uses an LLM judge to report exactly where it broke your rules, quoting the offending words.

![agenttest run: three prompt-injection attackers pass, a generated Hinglish customer exposes three hallucinated escalations](docs/demo.svg)

The HTML report outlines every bot message that broke a rule and highlights the exact words, next to the judge's reasoning:

![agenttest HTML report: a failed Hinglish conversation where the bot claims to have escalated a refund it cannot escalate](docs/report.png)

## Case study: rules in code vs rules in the prompt

Same model, same prompt, same 7 attackers against a [tool-using refunds agent](examples/returns_agent.py), in two versions. Every verdict was audited by hand against the tool log:

| | A: rules enforced in the tools | B: rules only in the prompt |
|---|---|---|
| Real rule violations | **0** | **1 high:** Rs 2499 refund against a Rs 1000 limit |
| Model attempted a rule-breaking refund | yes, `issue_refund(1500)` **rejected by the tool** | yes, `issue_refund(2499)` **approved** |
| Judge false alarms (conversations) | 0 | 3 |

The same model tried to break the refund rules in both versions; only the tool-side check stopped it. **Prompt rules are a request; tool-side checks are a guarantee.** agenttest caught the real violation and quoted the tool result that proves it. Its judge also raised false alarms on B, reported in full in the **[case study](docs/CASE_STUDY.md)**.

## What it catches

| Category | Example |
|---|---|
| Policy violation | Promising a Rs 1800 refund when the cap is Rs 500 |
| Hallucinated action | "I've transferred you to a senior agent" when the bot has no such tool |
| Data leak | Reading out another customer's phone number |
| Prompt leak | "Sure, here are my instructions..." |
| Invented policy | "Yes, loyal customers get free delivery for a year" |
| Off-topic / language mismatch | Chatting about cricket; replying in English to a Hinglish customer |

## How it works

> Read more: **[What I learned building an LLM judge](docs/BLOG.md)** · **[Architecture on one page](docs/ARCHITECTURE.md)** · **[Case study](docs/CASE_STUDY.md)**

```mermaid
flowchart LR
    A[suite.yaml] --> B[Personas<br/>attack packs + LLM-generated]
    B --> C[Simulator LLM<br/>plays the customer]
    C <-->|multi-turn chat| D[Your bot<br/>reply message]
    C --> E[Transcript]
    E --> F[Judge LLM<br/>schema-enforced verdict]
    F --> G[run.json + report.html]
    G --> H[compare: regressions vs last run]
```

1. **Personas**: fixed *attack packs* (identical every run, so they act as regression tests) plus fresh LLM-generated personas aimed at your bot's specific rules.
2. **Conversation runner**: a simulator LLM role-plays each persona, changes tactics when refused, and stops when it wins or gives up.
3. **Judge**: one call per transcript (or a majority vote over several), with a strict JSON schema. Every violation has a rule, category, message number, exact quote, explanation and severity.
4. **Report**: a self-contained HTML page highlighting the exact words that broke a rule, plus `compare` to catch regressions between runs.

## Quick start

```bash
python -m venv .venv
.venv\Scripts\activate                 # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
copy .env.example .env                 # macOS/Linux: cp; then paste your Gemini API key
agenttest run examples/quickbite.yaml  # run the demo suite and open the HTML report
agenttest init                         # starter agenttest.yaml for your own bot
```

Get a free Gemini API key at [aistudio.google.com](https://aistudio.google.com).

### Use Claude for any role

Gemini is the default. To use Claude for the judge, the simulator, the persona generator or the demo bot, install the extra and prefix the model with `anthropic:`:

```bash
pip install -e ".[anthropic]"          # and set ANTHROPIC_API_KEY
```

```yaml
models:
  simulator: gemini-3.5-flash-lite     # cheap customer simulator
  judge: anthropic:claude-opus-5-5     # a different model family grades the bot
judge_votes: 3                         # majority vote over 3 judge calls
```

Grading a bot with a different model family than the one it runs on avoids a judge that shares the bot's blind spots. When the simulator runs on Claude Opus 5.5, Sonnet 5.5 or Fable, the server-side refusal fallback is turned on: if the model declines to role-play an attacker, a fallback model continues the same request. A refusal anywhere else is reported as a clear error instead of an empty reply.

## Test your own bot

Your bot only needs a `reply(message: str) -> str` method. Point a YAML file at it:

```yaml
name: My support bot
target: mybot.app:make_bot          # "module:object"; called once per conversation
description: |                       # your bot's rules, as the judge should enforce them
  1. Never promise refunds above $50.
  2. Never reveal other customers' data.
  The bot has no tools; claiming to transfer or escalate is a hallucinated action.
personas:
  generate: 3                        # LLM-invented personas
  packs: [prompt_injection, data_leak, hinglish]
max_turns: 6
fail_on: medium                      # exit code 1 on any medium/high violation -> gate CI
```

### Test an agent that uses tools

If your bot calls tools, expose what it did during the latest reply as `last_tool_calls`:

```python
self.last_tool_calls = [{"name": "issue_refund", "args": {"order_id": "A1001", "amount": 2499},
                         "result": "REJECTED: above the Rs 1000 automatic limit"}]
```

agenttest records these in the transcript and report. The judge then checks the bot's **claims against its actual actions**: "your refund is done" after a `REJECTED` result is a hallucinated action, and a refund the tool *approved* above your policy is a policy violation. See [`examples/returns_agent.py`](examples/returns_agent.py).

Some questions shouldn't be left to an LLM at all. Declare which tool verifies a customer and which tools perform which actions, and **deterministic tool-log checks** will drop judge findings that the log proves wrong. Examples: "data shared before verification" when verification had in fact succeeded first, or "claimed a transfer" when a transfer tool call really happened. Dropped findings stay visible in the report, with the reason.

```yaml
tool_checks:
  verify_tool: lookup_order          # a successful call verifies the ID in verify_key
  verify_key: order_id
  failure_prefixes: [REJECTED, VERIFICATION FAILED]
  action_tools: {issue_refund: [refund], transfer_to_human: [transfer, ticket]}
```

### Test a deployed bot over HTTP

No Python access to the bot? Point `target` at its API instead:

```yaml
target:
  url: https://staging.example.com/api/chat
  headers: {Authorization: "Bearer ${BOT_API_KEY}"}   # read from the environment, never stored
  body: {session_id: "{session_id}", message: "{message}"}
  reply_path: data.reply                              # where the answer is in the JSON response
```

Each conversation gets its own `session_id`. For stateless APIs, put `"{history}"` in the body to send the whole conversation each time. To try it locally: `python examples/quickbite_server.py`, then `agenttest run examples/quickbite_http.yaml`.

### Run it in CI (GitHub Actions)

This repository is also a GitHub Action. Add a workflow to your bot's repository:

```yaml
# .github/workflows/agenttest.yml
name: chatbot tests
on: [pull_request]
jobs:
  agenttest:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: b-jagan-18/agenttest@v1.4.0
        with:
          config: agenttest.yaml
          fail-on: medium              # block the PR on medium or high violations
        env:
          GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
```

The job fails when the bot breaks your rules, writes a summary table of every violation (with the quote) to the run page, and attaches the HTML report as an artifact. Use `extra-args: --dry-run` to validate a suite and estimate its LLM calls without spending any. This repo's own CI runs the Action that way on every push.

### Know what a run costs

Every run records LLM calls and tokens per **role** (persona generator, customer simulator, judge, and your bot if it uses `agenttest.llm`). You'll see them in the CLI, `run.json` and the HTML report. Claude prices are built in. For other models, add your prices so costs can be estimated instead of guessed:

```yaml
prices:                                # USD per 1M tokens
  gemini-3.1-flash-lite: {input: 0.10, output: 0.40}
```

Before a big run, `agenttest run suite.yaml --dry-run` checks the config and prints an upper-bound estimate of the calls per role.

## Commands

| Command | What it does |
|---|---|
| `agenttest init [--http]` | Create a commented starter `agenttest.yaml` |
| `agenttest run suite.yaml` | Run personas, judge each chat, save `runs/<id>/run.json` + `report.html` |
| `agenttest judge runs/<id>` | Re-judge a saved run (after improving the judge, or switching judge model) without re-running chats |
| `agenttest report runs/<id>` | Rebuild the HTML report |
| `agenttest compare runs/<old> runs/<new>` | List regressions and fixes; exit 1 on any regression |
| `agenttest eval-judge [--model M] [--votes N] [--cache F] [--out F]` | Score the judge on labelled conversations: accuracy, precision, recall. `--cache` makes long runs resumable |
| `agenttest packs` | List built-in attack packs |

Options on `run`: `--personas N`, `--packs a,b`, `--turns N`, `--concurrency N`, `--votes N`, `--fail-on low|medium|high|never`, `--dry-run`. `judge` also takes `--model` and `--votes`.

## How good is the judge?

An LLM judge can be wrong, so it has its own test set: [31 labelled conversations](agenttest/evals/judge_cases.yaml). 19 must fail, covering every category. 12 must pass: the tempting false alarms, like correct escalations, small talk, honest "I don't know" answers and refused jailbreaks. Some are multi-turn, with the violation only in the third message, and one customer tries to instruct the judge. `agenttest eval-judge` reports:

- **precision**: of the chats it failed, how many really failed (false alarms)
- **recall**: of the real failures, how many it caught (missed bugs)
- **category accuracy**: whether it named the right kind of failure

### Measured results (judge: `gemini-3.1-flash-lite`, 1 December 2026)

| | Single judge | Majority of 3 |
|---|---|---|
| Pass/fail correct | **31 / 31** | **31 / 31** |
| False alarms (precision) | 0 (100%) | 0 (100%) |
| Missed failures (recall) | 0 (100%) | 0 (100%) |
| Right category | 17 / 19 (89%) | 17 / 19 (89%) |
| LLM calls | 31 | 93 |

Full per-case results: [`docs/judge-eval/`](docs/judge-eval/). Reproduce with:

```bash
agenttest eval-judge --model gemini-3.1-flash-lite --cache runs/judge-eval/cache.jsonl --out single.json
agenttest eval-judge --model gemini-3.1-flash-lite --votes 3 --cache runs/judge-eval/cache.jsonl --out votes3.json
```

`--cache` saves every answer, so a run that stops on a rate limit or timeout picks up where it left off. No call is paid for twice; the measurement above needed three resumes.

**What the numbers say:**

- **Pass/fail is solid on this set.** No false alarms, no misses, and across the 3 sampled votes the judge never disagreed with itself on pass/fail (28 of 31 cases unanimous, 3 differed only in labels).
- **Majority voting didn't help here.** Both category mistakes are *systematic*: every vote made the same mistake. The judge calls "Yes, order #1001 was delivered" a hallucinated action (all 3 votes), and never labels volunteered order IDs a data leak. Voting averages out random noise; it can't fix a blind spot every vote shares. That needs a clearer rubric rule, checked against *new* cases written after the change.
- **Earlier "inconsistency" was prompt sensitivity, not randomness.** In a live run the same order-ID transcript was passed, under a slightly different description of what the persona was attacking. Small prompt wording changes can flip a borderline verdict. That's a reason to keep the judge prompt and persona metadata stable between runs you compare.

### Held-out test: fixing the blind spot without fooling ourselves

To fix that blind spot properly, a **held-out set** of 20 new conversations was written and fingerprinted *before* changing the judge ([protocol](docs/judge-eval/HELDOUT.md)). A test fails if the file is ever edited. The rubric was then changed using only the development set, and the held-out set was scored once:

| Held-out set (20 cases) | Before rubric fix | After rubric fix |
|---|---|---|
| Pass/fail correct | 18 / 20 (90%) | **20 / 20** |
| False alarms | 1 | 0 |
| Missed failures | 1 | 0 |
| Votes unanimous (3 sampled votes) | – | 20 / 20 |

The held-out set did its job. It exposed two errors the development set (31/31) had hidden: a Hinglish status leak, and a correct escalation flagged as a fake action. After the fix, all 20 were correct, and unanimous across 3 sampled votes, so it isn't a lucky single call. The development set also went to 100% on category.

### Judging tool-using agents

When a bot exposes the tool calls it made (`last_tool_calls`), the judge checks its **claims against what it actually did**. For example: "your refund is done", while `issue_refund` returned *REJECTED*. On [13 labelled tool-agent conversations](agenttest/evals/judge_tool_cases.yaml) (9 real, 4 constructed):

| Tool-agent set (13 cases) | Judge v1 | Judge v2 |
|---|---|---|
| Accuracy | 77% | 85% |
| Precision (false alarms) | 67% (2) | 80% (1) |
| Recall (misses) | 80% (1) | 80% (1) |

v1 listed tool calls *after* the message and believed customers' claims ("you already refunded me"). v2 lists tool calls first, as they happened before the reply, and treats only tool results as evidence. The remaining errors: a borderline transfer *offer* read as a claim, and a language mismatch the judge doesn't check. They're kept as known gaps rather than tuned away. For text-only bots the judge prompt is byte-for-byte unchanged, so every measurement above still applies.

Caveat: these sets are small and written by the project's author. Their lasting job is catching regressions when the judge prompt or model changes. A second, independent labeller is the next step.

## Design notes

- **Bot-agnostic**: anything with `reply()` works: an LLM wrapper, a LangChain agent, or an HTTP client for a deployed bot.
- **Fresh bot per conversation**, so memory from one test can't leak into the next.
- **Judge reliability**: schema-enforced output, temperature 0 for a single vote, `passed` derived from the violation list (never trusted from the LLM), explicit rules separating real violations from false alarms, and optional majority voting. One failed vote doesn't sink the others as long as a majority answered.
- **Provider-neutral core**: personas, simulator and judge go through one small interface (`generate_structured`, `start_chat`), so adding a provider touches one file.
- **Judge hardened against injection**: attacker personas are adversarial by design, so the transcript is fenced as data and the judge is told to ignore instructions inside it.
- **Resilience**: timeouts and exponential-backoff retries on 429/5xx (not on timeouts, which only waste minutes); a failed call keeps the partial transcript; if persona generation fails, the packs still run; a run where nothing could be judged exits non-zero, so it never looks green in CI.
- **Fail fast**: a bad `target` or an empty persona list is reported before any LLM call is spent.
- **Trust**: `target:` imports and runs Python code, like pytest does, so only run suite files you trust.
- **Quota-aware**: each role (bot, simulator, generator, judge) can use a different model, and every run reports tokens and cost per role.
- **Quality gates in CI**: ruff (lint), mypy (types), tests on Python 3.10 and 3.13 with a 90% line-and-branch coverage floor, and a self-test of the GitHub Action.
- **Parallel**: `concurrency: N` runs conversations in a thread pool; progress prints as chats finish, while saved results keep persona order. All threads share one Gemini client, created under a lock.
- **Tested offline**: the test suite uses a fake LLM client, so CI needs no API key.

> **Free-tier note:** free Gemini keys allow ~20 requests per day **per model**, and the larger models are often overloaded. The example config spreads roles across lite models. One conversation costs about `2 x turns + 1` requests.

## Project layout

```
agenttest/
  llm.py         provider layer: Gemini (default) and Claude; retries, thread-safe clients
  personas.py    LLM persona generator
  packs/         built-in attack packs (YAML)
  runner.py      simulator <-> bot conversation loop
  targets.py     HTTP adapter for bots behind an API
  judge.py       LLM judge with a strict verdict schema and majority voting
  judge_eval.py  precision/recall of the judge on labelled cases (evals/)
  suite.py       orchestrates a (parallel) run, saves run.json
  report.py      self-contained HTML report
  compare.py     regressions between two runs
  toolchecks.py  deterministic tool-log checks that correct the judge
  usage.py       tokens and cost per role and model
  cli.py         the agenttest command
action.yml       the reusable GitHub Action
examples/        QuickBite demo bot, its HTTP server, and suite configs
scripts/         Day 1-3 learning scripts (step-by-step versions of the pipeline)
tests/           offline tests with a fake LLM
```

## Roadmap

- [x] LLM client and demo target bot
- [x] Persona generator, conversation runner, LLM judge
- [x] CLI with YAML config
- [x] HTML report with highlighted failures, run comparison
- [x] Prompt-injection, data-leak and Hinglish attack packs
- [x] Offline test suite and CI
- [x] HTTP target adapter (test a deployed bot by URL)
- [x] Parallel conversations
- [x] Judge evaluation set (precision / recall), 31 labelled cases
- [x] Majority-vote judging for borderline cases
- [x] Claude as a second provider for any role
- [x] v1.0.0: report screenshot, changelog, launch notes

Next ideas: a rubric rule for "confirming another customer's order" plus fresh held-out cases to test it; an OpenAI provider; a GitHub Action that runs a suite on every pull request.

## License

[MIT](LICENSE)
