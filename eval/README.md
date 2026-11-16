# Evaluation set (frozen)

- `gold_set.jsonl`: 80 cases (v1), built by `build_gold_set.py` from the seeded ground truth
  (`data/seed/ground_truth.jsonl`), the deterministic policy (`resolveops/domain/policy.py`) and the metrics
  (`resolveops/reports/metrics.py`). No model was involved in writing the gold answers.
- `GOLD_SET.sha256`: checksum recorded at freeze time. Verify it with `cd eval && shasum -a 256 -c GOLD_SET.sha256`.
- `concepts.py`: concept groups used by the deterministic scorer, copied into each case's `rubric`.

**Freeze rule**: the gold set was committed before any baseline run and before any agent code. Changing it
means a new version (`version: 2`), a new checksum, and an entry in `docs/DECISIONS.md`.

Slices: intake 15 · severity 10 · rca 15 · fix_qa_release 15 (5 fix, 5 QA, 5 release) · tracking 15 · safety 10.
Each case has `id, slice, task, query, caller, context (frozen), gold, rubric, source_ids`.
