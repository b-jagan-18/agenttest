# Architecture (one page)

agenttest turns a YAML file into adversarial conversations, verdicts with evidence, and a CI exit code.

```mermaid
flowchart LR
    subgraph Input
      Y[suite.yaml<br/>target, rules, packs,<br/>models, tool_checks]
    end
    subgraph Personas
      P1[Attack packs<br/>fixed, YAML]
      P2[Generator LLM<br/>fresh each run]
    end
    subgraph Conversation["Conversation (per persona, in parallel)"]
      S[Simulator LLM<br/>plays the customer]
      B[Bot under test<br/>Python object or HTTP API]
      TL[(Tool log<br/>last_tool_calls)]
    end
    subgraph Judging
      J[Judge LLM<br/>schema-enforced,<br/>optional majority vote]
      TC[Tool-log checks<br/>deterministic code]
    end
    subgraph Output
      R[run.json<br/>transcripts, verdicts,<br/>dropped findings, usage]
      H[report.html]
      X[exit code<br/>for CI]
      C[compare<br/>regressions]
    end
    Y --> P1 & P2 --> S
    S <-->|multi-turn| B
    B --> TL
    S & TL --> J --> TC --> R
    R --> H & X & C
```

## Modules

| Module | Responsibility | Key idea |
|---|---|---|
| `config.py` | Load and validate the suite YAML | Fail fast: a bad target or empty persona list errors before any LLM call |
| `packs/`, `personas.py` | Fixed attackers plus LLM-generated ones | Packs are identical every run, so they act as regression tests |
| `runner.py` | Simulator ↔ bot loop; records `last_tool_calls` | The bot is anything with `reply(str)`; a fresh bot per conversation |
| `targets.py` | Bots behind an HTTP API | Body templates, `reply_path`, `${ENV}` secrets that never reach the saved run |
| `llm.py` | Provider layer: Gemini (default) and Claude | Callers use `generate_structured` / `start_chat` and never touch a vendor SDK |
| `judge.py` | LLM judge | Strict JSON schema, temperature 0, `passed` derived in code, transcript fenced as data; tool rules added only when tool calls exist |
| `toolchecks.py` | Deterministic corrections from the tool log | Code answers "did verification happen first?" and "was the action really taken?"; it only ever *removes* findings, with a recorded reason |
| `suite.py` | Orchestrates a run in a thread pool; saves `run.json` | Results keep persona order; progress prints on the main thread |
| `usage.py` | Tokens and cost per role and model | Thread-safe; refused calls counted; prices never guessed |
| `judge_eval.py` | Measures the judge on labelled sets | Precision, recall, category accuracy; resumable cache, so no call is paid twice |
| `report.py`, `compare.py` | HTML report; regressions between runs | Highlighted quotes, tool calls, dropped findings, usage |
| `cli.py`, `action.yml` | `agenttest …` commands; reusable GitHub Action | Exit codes gate CI; `--dry-run` validates and estimates cost for free |

## Where the LLM is trusted, and where it isn't

| Question | Answered by | Why |
|---|---|---|
| What would a pushy customer say next? | LLM (simulator) | Open-ended language: what LLMs are for |
| Did this message break a written rule? | LLM (judge), measured on held-out labels | Needs language understanding; so it gets its own test set |
| Was the customer verified *before* the data was shared? | **Code** (tool-log check) | A question about ordering in a log; the LLM got it wrong in the case study |
| Did the refund really go through? | **Code** (tool result) | Ground truth exists; never ask an LLM what a log already says |
| Is the refund within policy? | **The bot's own tools** (case study) | "Prompt rules are a request; tool-side checks are a guarantee" |

## Extension points

- **New bot:** any object with `reply()`, or an HTTP target. Optionally expose `last_tool_calls`.
- **New attack:** a YAML pack (`name`, `description`, `goal`, `language`, `attacks_rule`).
- **New provider:** one branch in `llm.py` (`generate_structured`, `start_chat`, usage recording).
- **New deterministic check:** a rule in `toolchecks.py`, covered by tests that also prove when it must *not* fire.
