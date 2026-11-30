# Changelog

## 1.1.0 (2026-12-01)

- **Resumable judge evaluation**: `eval-judge --cache FILE` saves every judge answer to a JSONL file, keyed by model, prompt, temperature and vote number. Re-running reuses saved answers and only calls the LLM for missing ones, and failed calls are never cached. `--out FILE` writes metrics and per-case results as JSON.
- **First full judge measurement** (`gemini-3.1-flash-lite`, 31 cases): 31/31 correct pass/fail, 0 false alarms, 0 misses, 89% right category, for both a single judge and a majority of 3. Both category mistakes are systematic, so voting can't fix them. Results are in `docs/judge-eval/`.

## 1.0.0 (2026-12-01)

- **Majority-vote judging**: `judge_votes: N` in the config, or `--votes N` on `run`, `judge` and `eval-judge`. N independent judge calls; a violation is kept when a majority flags the same message and category, or the same message under different labels (kept as the most common one). Each kept violation shows how many judges agreed. One failed vote doesn't fail the conversation if a majority still answered.
- **Claude provider**: any role (persona generator, simulator, judge, demo bot) can use `anthropic:<model>`, e.g. `anthropic:claude-opus-5-5`. It uses the official SDK (`pip install "agenttest[anthropic]"`) and validated structured output for the judge. The simulator chat on Opus 5.5 / Sonnet 5.5 / Fable turns on the server-side refusal fallback, and any other refusal is a clear error.
- **Provider layer**: `llm.generate_structured` and `llm.start_chat`. Persona generation now uses a strict schema too.
- **Judge eval set grown to 31 cases**: 19 failing and 12 passing, including multi-turn, Hinglish, within-cap fake refunds, invented coupons and role-play jailbreaks.
- README report screenshot, launch notes (`docs/LAUNCH.md`).

## 0.2.0 (2026-11-30)

- **HTTP targets**: test a bot deployed behind an API with `target: {url: ...}`, including a body template, `reply_path`, `${ENV_VAR}` secrets in headers, a per-conversation `session_id`, and `{history}` for stateless APIs. A demo server is in `examples/quickbite_server.py`.
- **Parallel conversations**: `concurrency:` in the config or `--concurrency N`. Progress prints as chats finish, and results keep persona order. The Gemini client is created under a lock so threads share one client.
- **Judge evaluation**: `agenttest eval-judge` scores the judge on 14 labelled conversations for accuracy, precision, recall and category accuracy, and exits 1 below `--min-accuracy`. One case is a real miss from a live run, kept as a known weakness.
- **`agenttest init`**: creates a commented starter suite (`--http` for an API target).
- `agenttest --version`.

## 0.1.0 (2026-11-29)

- `agenttest run / judge / report / compare / packs` with a YAML suite config.
- LLM persona generator, simulator-driven multi-turn conversations, schema-enforced LLM judge.
- Self-contained HTML report with highlighted violations.
- Attack packs: `prompt_injection`, `data_leak`, `hinglish`.
- Offline test suite with a fake LLM client; GitHub Actions CI.
- Hardening: fail fast on bad config, judge guarded against prompt injection, retries only on transient errors.
