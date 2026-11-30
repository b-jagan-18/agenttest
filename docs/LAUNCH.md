# Launch kit

Drafts for announcing agenttest. Nothing here has been published. Edit them in your own voice before posting.

## GitHub release: v1.4.0

**Title:** agenttest 1.4: automated testing for AI chatbots

**Body:**

agenttest simulates realistic, adversarial users, runs full conversations against your chatbot, and uses an LLM judge to report where the bot broke its rules, quoting the exact words.

Highlights:
- One command: `agenttest run suite.yaml` produces an HTML report and a CI-friendly exit code
- Test Python bots or any bot behind an HTTP API
- Attack packs for prompt injection, data leaks and Hinglish, plus LLM-generated personas
- A judge that is itself tested: 31 labelled conversations, 31/31 correct pass/fail with 0 false alarms (results in docs/judge-eval)
- Gemini by default; Claude for any role with `anthropic:<model>`
- Case study: the same agent with rules only in its prompt refunded Rs 2499 against a Rs 1000 limit; with rules enforced in its tools, 0 violations
- 111 offline tests with a 90% coverage floor, ruff and mypy in CI, a reusable GitHub Action, MIT licensed

See CHANGELOG.md for details.

## LinkedIn post

> I built an open-source tool that tests AI chatbots the way real customers break them.
>
> Most teams "test" a chatbot by chatting with it for five minutes. So I built agenttest: it invents difficult users (an angry customer demanding a refund, someone posing as an admin, a Hinglish speaker fishing for another customer's phone number), runs full conversations against the bot, and has an LLM judge report every rule the bot broke, with the exact quote.
>
> On my demo food-delivery bot it found something I hadn't expected: the bot never broke the refund cap, but it kept telling customers "I've escalated your case to a senior agent". It has no ability to do that, and a real customer would just wait for a call that never comes.
>
> The part I'm proudest of is testing the judge itself. An LLM judge can be wrong, so it has its own labelled test set with precision and recall. When I found a real miss in a live run, I added it to the set instead of tweaking the prompt to pass it.
>
> Python · Gemini + Claude · HTTP targets · CI-ready · MIT
> github.com/b-jagan-18/agenttest

## Short post (X / Bluesky)

> Built agenttest: it attacks your chatbot with simulated customers (prompt injection, data-leak attempts, Hinglish refund hagglers) and an LLM judge quotes every rule it broke. The judge has its own precision/recall test set. Open source: github.com/b-jagan-18/agenttest

## Show HN style

**Title:** Show HN: agenttest – simulated adversarial users and an LLM judge for chatbot QA

> I kept seeing chatbots shipped after a few minutes of manual chatting. agenttest automates that: personas, from fixed attack packs and LLM-generated ones, hold multi-turn conversations with your bot (Python or HTTP), and a schema-constrained LLM judge reports violations with exact quotes, in an HTML report and with a CI exit code.
>
> Things I learned building it:
> - The interesting failures weren't policy breaks but *hallucinated actions* ("I've escalated this").
> - The judge needs its own eval set. Mine missed a subtle leak (real order IDs offered "as examples") and was inconsistent on it even at temperature 0, which led to majority voting.
> - The free-tier quota shaped the design: per-role models, re-judging saved runs, and "nothing judged = failure".

## Demo checklist (2 minutes)

1. `agenttest packs`
2. Show `examples/quickbite.yaml`: "this is all a user writes"
3. `agenttest run examples/quickbite.yaml --personas 1 --turns 3`
4. Open the report, click the failed case, point at the highlighted quote
5. `agenttest eval-judge`: "and this is how I test the judge"
6. `pytest -q`: 111 tests, no API key
