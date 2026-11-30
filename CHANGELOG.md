# Changelog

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
