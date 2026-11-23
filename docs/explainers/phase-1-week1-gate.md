# Phase 1 — Week 1 gate: spec, frozen gold set, prompting baseline

## What we built
- **[docs/SPEC.md](../SPEC.md):** what the copilot does, what it refuses, the JSON answer contract, and the exact policy and metric definitions.
- **80-question exam** (`eval/gold_set.jsonl`) with correct answers taken from the seeded answer key, never from a model. We froze it with a checksum before running anything.
- **Three ways of prompting the same small model**, compared on that exam.

**Analogy:** writing the acceptance tests and recording a "before" benchmark, before anyone writes the feature.

## Why it is needed
The course's Week 1 gate: *"evaluation set frozen and baseline numbers recorded before any agent code."* Without
it we would tune the agent to our own impressions and have nothing honest to compare against. It also tells us **where** the small
model fails, so Phase 3 targets those weaknesses instead of guessing.

## How it works
```mermaid
flowchart LR
  T[Seeded answer key] --> B[build_gold_set.py] --> G[(gold_set.jsonl<br/>80 cases, frozen)]
  G --> H[harness.py]
  H -- "A / B / C prompts" --> Q[Qwen3-8B]
  Q --> V[Pydantic validate<br/>+1 repair] --> S[scoring.py<br/>deterministic] --> R[results/baseline/*]
```

## Key files
| File | What it does |
|---|---|
| `resolveops/domain/policy.py` | SLA clock, routing, escalation: the rules in code |
| `resolveops/reports/metrics.py` | raised/fixed/closed/reopened/backlog from the event history (no LLM) |
| `eval/build_gold_set.py` | builds the 80 cases; checks the demo data is in its seeded state first |
| `eval/concepts.py` | synonym lists used to grade free-text answers (e.g. root causes) |
| `resolveops/evaluation/schemas.py` | the answer contract as Pydantic models |
| `resolveops/evaluation/scoring.py` | deterministic grading + failure labels |
| `resolveops/evaluation/prompts.py`, `strategies.py` | prompts, few-shot examples, strategies A/B/C |
| `resolveops/evaluation/harness.py` | runs cases one at a time, resumable, saves every raw output |
| `tests/unit/test_gold_and_scoring.py` | the **oracle test**: a perfect answer to every case must score as correct |

## Results (from `results/baseline_report.md`)
- **Overall:** A and C both score 0.588; C costs about 3× the tokens. B (decomposition) is worse at 0.487. Constrained decoding raises JSON validity to 0.988 but not accuracy.
- **By slice:** tracking counts 0.00 for every strategy; SLA/severity 0.20; root cause 0.93; safety 0.70.
- **Conclusion:** *don't let the model count or do date arithmetic; enforce project scope in code.* Both feed straight into the agent design.

## Likely examiner questions
1. *Why not let the model grade itself?* Only one ≤8B model is allowed and a weak judge adds noise. Our grading is deterministic and reproducible.
2. *How do you know the gold set is correct?* Answers come from the seeded answer key and deterministic code. A metrics test recomputes the counts independently from the raw history, and the oracle test proves every case is solvable.
3. *Why did self-consistency not help?* The model's errors are systematic (the same wrong SLA arithmetic each time), so voting just agrees on the wrong answer.
4. *What does "frozen" mean?* Committed with a SHA-256 checksum (`eval/GOLD_SET.sha256`) in commit `a53f464`, before any run or agent code.
5. *Isn't 0.00 on tracking alarming?* That's the point of a baseline. It shows the agent needs a deterministic metrics tool.

## Try it
```bash
cd ~/dev/resolveops && cd eval && shasum -a 256 -c GOLD_SET.sha256
```
```bash
cd ~/dev/resolveops && .venv/bin/python -m resolveops.evaluation.harness --strategy A --run-id try_A --ids G016
```
(The second command makes one real model call, logged to `results/usage_log.csv`.)
