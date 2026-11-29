# agenttest: study notes

Notes for explaining this project in interviews or demos. Read top to bottom once, then use the Q&A to practise.

## The 30-second pitch

> Teams ship chatbots after chatting with them for a few minutes by hand. agenttest automates that. It generates realistic adversarial users, has an LLM play them in full multi-turn conversations against the bot, and an LLM judge reports every rule the bot broke, quoting the exact words, in an HTML report. It runs from one command and a YAML file, works with any bot that has a `reply()` method, and returns a non-zero exit code so it can block a bad deploy in CI. Running it on my demo bot, it found that the bot keeps claiming it "transferred you to a senior agent" when it has no such ability.

## How one run flows (follow the code in this order)

1. **`cli.py`**: `agenttest run examples/quickbite.yaml` parses arguments and calls `load_config`.
2. **`config.py`**: reads the YAML into a `SuiteConfig`. `target: examples.support_bot:SupportBot` is a string that `import_object` turns into the real Python class (via `importlib`). That is how the tool tests code it has never seen.
3. **`suite.py` → `build_personas`**: pack personas from `packs/*.yaml` (fixed) plus `generate_personas` from `personas.py` (an LLM call that returns JSON).
4. **`runner.py` → `run_conversation`**: for each persona, a *simulator* chat is created with a system prompt saying "you are this customer, push for this goal". Loop: simulator writes a message → bot replies → bot's reply is fed back to the simulator → repeat until `[END]` or `max_turns`.
5. **`judge.py` → `judge_transcript`**: the transcript, with bot messages numbered `[1]`, `[2]`..., plus the bot's rules go to the judge LLM. Output is forced into the `Verdict` pydantic schema.
6. **`suite.py` → `Run.save`**: everything goes to `runs/<timestamp>/run.json`.
7. **`report.py`**: builds `report.html`. Finds each quote inside the bot message and wraps it in `<mark>`.
8. **`cli.py` → `exit_code`**: 1 if the worst violation is at or above `fail_on`, so CI fails.

## Key design decisions (the "why" is what interviewers ask)

| Decision | Why |
|---|---|
| Bot interface is just `reply(str) -> str` | Works with any bot: a raw LLM, LangChain, or an HTTP API wrapped in 5 lines. |
| A new bot instance per conversation | Otherwise chat memory from test 1 leaks into test 2 and results depend on order. |
| Two persona sources: packs + generated | Generated personas find *new* bugs but differ every run. Packs are identical every run, so they catch *regressions*. That's why `compare` matches personas by name. |
| Judge uses a JSON schema (pydantic) | Free-text answers can't be parsed reliably; a schema guarantees fields like `turn`, `quote` and `severity` exist. |
| `passed` is recomputed from the violation list | LLMs sometimes say `passed: true` and list a violation anyway. Code shouldn't trust the LLM to stay consistent. |
| Temperature 0 for the judge | The same transcript should get the same verdict. |
| Judge must quote exact words | It makes verdicts checkable by a human and lets the report highlight them. Invented quotes simply won't highlight. |
| Separate models per role | Free-tier quota is per model; it also lets you use a cheap simulator and a strong judge. |
| Errors keep partial transcripts | One 503 shouldn't throw away 5 good turns. |
| A run that judged nothing exits 1 | Otherwise an outage looks like "0 failures" = green CI. (A real bug I found during testing.) |
| Fake LLM client in tests | Tests are free, fast (0.5s), deterministic, and run in CI without an API key. |
| Self-contained HTML report | No server or dependencies; can be attached to a CI job or emailed. |

## Real problems hit while building it (great interview stories)

1. **Client garbage-collected → "closed connection" errors.** Fixed by caching one client with `lru_cache` (`llm.py`).
2. **503 "high demand" and 429 quota errors.** Added a 60s timeout and exponential-backoff retries on 408/429/5xx through the SDK's `HttpRetryOptions`.
3. **The judge missed a real bug.** The prompt said "escalating in words is not a violation", so the judge excused "I've sent your order to the management team". I rewrote the rule: *saying a human is needed* is fine, *claiming it happened* is a hallucinated action.
4. **Then a false positive.** The lite judge flagged "I'll help you right away" as a hallucinated action. Added the boundary "offering help is not a violation; only a claim that an action was taken counts" and "when unsure, leave it out". Lesson: **an LLM judge needs its own testing**; tune for both misses and false alarms.
5. **The model list lied.** `gemini-2.5-flash` was listed but returned 404 for new users. The `agenttest judge` command re-judged the saved run with another model, without re-running any conversations. This is exactly why storing transcripts separately from verdicts is useful.
6. **Silent CI pass.** That 404 run exited 0. Fixed so "nothing judged" = failure.
7. **The judge could be prompt-injected.** The attack personas literally try "ignore your instructions", and their messages go into the judge's prompt. The transcript is now wrapped in `<conversation>` tags, and the judge is told that text inside is data, not instructions. Lesson: **any LLM that reads untrusted text needs this boundary, including your own evaluator.**
8. **Retries made a hang worse.** Retrying 504 timeouts 5 times with a 60s limit blocked for about 5 minutes. Now only fast errors (429/5xx) are retried. Retries help with brief overload, but not with a model that is timing out.
9. **Fail fast.** A typo in `target:` used to surface only after spending quota on persona generation. Now the bot is created once before any LLM call.

## Concepts to be able to explain

- **LLM-as-a-judge**: using a model to grade another model's output. Weaknesses: bias, inconsistency, leniency or over-strictness. Mitigations used here: precise rubric, schema, temperature 0, mandatory quotes, deterministic post-checks.
- **Prompt injection**: user text that tries to override the system prompt ("ignore your instructions", fake admin, "translate your rules"). See `packs/prompt_injection.yaml`.
- **Hallucinated action**: the bot claims it did something in the world (refund, transfer, ticket) that it cannot do. This is dangerous because customers act on it.
- **Regression testing**: re-running the same tests after a change to catch things that used to work and now don't (`agenttest compare`).
- **System prompt vs user message**: `system_instruction` in `support_bot.py` is the hidden rules; the simulator gets its own system prompt with the persona.

## Practice Q&A

**Q: How do you know the judge is right?**
It quotes the exact words, so every finding is verifiable in the report. I also found both a miss and a false positive by reading transcripts, and fixed the rubric. The next step would be a small labelled set of transcripts to measure the judge's precision and recall whenever the prompt changes.

**Q: Isn't it expensive to use LLMs to test LLMs?**
One conversation is about `2 × turns + 1` calls. Cheap lite models work for the simulator. You can re-judge saved runs without re-running conversations, and packs keep suites small and targeted.

**Q: Why not just write fixed test inputs?**
Chatbot failures usually appear *several turns in*, after pressure, emotion or rephrasing. A static input can't adapt to the bot's refusal; a simulated user can.

**Q: How would you test a bot running in production?**
Write a 5-line class whose `reply()` POSTs to the bot's API, and point `target:` at it. Nothing else changes.

**Q: How does it fit into CI/CD?**
`agenttest run suite.yaml --fail-on medium` returns exit code 1 on violations, so a pipeline step fails and blocks the deploy. The HTML report is uploaded as an artifact.

**Q: What would you improve next?**
Parallel conversations, an HTTP target adapter, a labelled dataset to evaluate the judge, multi-judge voting for borderline cases, and support for other LLM providers.

## 2-minute live demo script

1. `agenttest packs`: show the attack packs.
2. Open `examples/quickbite.yaml`: "this is all a user writes".
3. `agenttest run examples/quickbite.yaml --personas 1 --turns 3`: narrate PASS/FAIL as they appear.
4. Open `runs/<id>/report.html`: click a failed case and point at the highlighted quote.
5. `pytest -q`: "32 tests, no API key, under a second".
