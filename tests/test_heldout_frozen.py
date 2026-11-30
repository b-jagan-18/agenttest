"""The held-out judge test set must never change after it was frozen (see docs/judge-eval/HELDOUT.md)."""

import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_heldout_set_is_unchanged():
    content = (ROOT / "agenttest/evals/judge_heldout.yaml").read_bytes().replace(b"\r\n", b"\n")
    recorded = re.search(r"sha256: ([0-9a-f]{64})", (ROOT / "docs/judge-eval/HELDOUT.md").read_text())
    assert recorded, "fingerprint missing from HELDOUT.md"
    assert hashlib.sha256(content).hexdigest() == recorded.group(1), (
        "judge_heldout.yaml changed after it was frozen. Tune on judge_cases.yaml instead, "
        "or start a new held-out set with a new fingerprint and say so in HELDOUT.md."
    )


def test_heldout_and_dev_sets_do_not_overlap():
    from agenttest.judge_eval import load_dataset
    dev = {c.id for c in load_dataset()[1]}
    heldout_cases = load_dataset(ROOT / "agenttest/evals/judge_heldout.yaml")[1]
    assert not dev & {c.id for c in heldout_cases}
    dev_texts = {t["text"] for c in load_dataset()[1] for t in c.transcript.turns if t["role"] == "bot"}
    assert not dev_texts & {t["text"] for c in heldout_cases for t in c.transcript.turns if t["role"] == "bot"}
