# Phase 4 — Evaluation: agent vs baseline

## What we did
We ran the Phase 3 agent on the **same 80 frozen gold questions** as the Week 1 baseline, with the same inputs. The agent
additionally had its tools, planner and critic. Then we compared the two **case by case**, sorted every failure into the course's
four categories, and checked how much of the gain came from the model using tools versus the critic's code corrections.

**Analogy:** an A/B test of a new release against the old one on the same regression suite, with a root-cause tag on every failing test.

## Why it is needed
Course Week 3–4 requires:
- end-to-end accuracy against the Week 1 set;
- task completion, average tool calls, cost and latency per query;
- a failure taxonomy (retrieval miss, reasoning error, tool-call error, hallucination).

It is also the evidence for the graded section *"what we did to compensate for a small model"*.

## Results (from `results/evaluation_report.md`)
- **Accuracy:** 0.588 → **0.800**. The agent fixed 17 cases and broke none (sign test p = 1.5 × 10⁻⁵).
- **Task completion:** 1.000. **JSON validity:** 1.000.
- **Cost:** about 2× the tokens per case; median latency 5.3 s.
- **Failures:** 0 hallucinations and 0 retrieval misses. 5 tool-call errors (wrong date window) and 11 reasoning errors (labels).
- **Critic ablation:** without the critic's code corrections the agent would score 0.762. Most of the gain comes from **giving the model the facts through tools**.
- **An honest regression:** the agent copies the reporter's severity every time, worse than the baseline on the 4 cases built to catch this.
  The cause is our own tool output (`current_priority`). The fix is identified but deliberately **not** applied on this test set.

## Key files
| File | What it does |
|---|---|
| `scripts/make_evaluation_report.py` | Comparison, sign test, taxonomy rules, critic ablation, anchoring analysis |
| `results/evaluation/comparison.json`, `tables.md` | Generated numbers (the source for the report) |
| `results/baseline/eval_AGENT/cases.jsonl` | Every case: raw model outputs, tool calls, critic corrections, trace ID |
| `results/evaluation_report.md` | The written report |

## New concepts
| Concept | Plain English | Comparison |
|---|---|---|
| Paired comparison | Compare two systems on the *same* cases: who fixed what, who broke what | A/B test on one regression suite |
| Sign (McNemar) test | Is "17 fixed vs 0 broken" more than luck? (p = probability under "no difference") | significance in A/B experiments |
| Ablation | Remove one component and measure again | feature-flag off experiment |
| Anchoring bias | The model copies a number it was shown instead of judging | — |
| Tuning on the test set | Fixing the system until it passes the exam questions it is graded on; inflates scores | over-fitting to UAT data |

## Likely examiner questions
1. *Is 0.800 believable?* Every number comes from per-case files with raw outputs and trace IDs. The token ledger matches the case records exactly, and the gold set predates the agent.
2. *Isn't the agent just the critic overwriting answers?* The ablation scores the model's own answers at 0.762, against 0.800 final; code corrections changed 3 cases.
3. *Why didn't you fix the remaining failures?* We found them on the test set; fixing and re-running there would inflate the score. The fixes are listed and would be validated on new cases.
4. *Where does the agent cost more?* 2.39 LLM calls and 0.62 tool calls per case: about 2× the tokens and 1.9× the median latency.
5. *What was the biggest single lesson?* For a small model, put facts (counts, SLA, access rules) in code or tools and let the model do judgement and wording. Then check whether the model copies tool fields where it should judge (the severity anchoring).

## Try it
```bash
cd ~/dev/resolveops && .venv/bin/python scripts/make_evaluation_report.py | head -25
```
```bash
cd ~/dev/resolveops && .venv/bin/python -c "import json; r=[json.loads(l) for l in open('results/baseline/eval_AGENT/cases.jsonl') if '\"G058\"' in l][0]; print(r['meta']['tool_calls'], r['answer']['result'])"
```
