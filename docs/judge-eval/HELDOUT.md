# Held-out evaluation protocol

The judge prompt is tuned only on the **development set** (`agenttest/evals/judge_cases.yaml`, 31 cases). The **held-out set** (`agenttest/evals/judge_heldout.yaml`, 20 cases) is used for one before-and-after measurement and never for tuning.

1. The held-out set was written on 2026-12-01, **before** the rubric change it evaluates. The previous commit is `df5cc27`.
2. Its fingerprint, with line endings normalised to LF:

   ```
   sha256: ead0e906b5ee67af590be65ca87a1a6636a34125e0f023bfa7e452ee5c381c02
   ```

   `tests/test_heldout_frozen.py` fails if the file changes, so an edit can't slip in silently.
3. Baseline: score the current judge on the held-out set.
4. Change the judge prompt, looking only at development-set results.
5. Score the changed judge on the held-out set once, and report that number as it is.

Labels were written by the project author. A second, independent labeller is planned, to measure label agreement.
