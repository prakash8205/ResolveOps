# Submission checklist (Track B brief → evidence)

Status: ✅ done and evidenced · 🟡 done with a stated gap · ⬜ the team must do it.
Automatic number check: `.venv/bin/python scripts/check_traceability.py` → **32/32 claims traced** (`results/traceability_check.json`).

## What the team must build
| Brief requirement | Evidence | Status |
|---|---|---|
| I. Written specification: what it does, refuses, what a correct answer is | `docs/SPEC.md` | ✅ |
| I. 60–100 queries with gold answers, **before any code** | `eval/gold_set.jsonl` (80), frozen `a53f464` (12:51) before the agent `e86a4ab` (18:33); SHA-256 unchanged | ✅ |
| II. ≥3 prompting strategies compared | A / B / C + constrained ablation, `results/baseline_report.md` | ✅ |
| II. Document how the small model breaks | `results/baseline_report.md` §3–4; technical report §4 | ✅ |
| III. 500–2,000 documents | 545 (`data/corpus/PROVENANCE.csv`) | ✅ |
| III. Chunking experiments | 256 vs 450 bge tokens, `results/retrieval_report.md` | ✅ |
| III. Hybrid BM25 + dense, a reranker | `resolveops/rag/retrieve.py`; reranker measured and turned off on evidence (D-035) | ✅ |
| III. Citation-grounded answers | `DOC-…#chunk@v1` and `WI-…` citations; critic removes work-item citations not in the evidence | ✅ |
| III. Recall@k measured separately | `results/retrieval_report.md` | ✅ |
| IV. ≥3 tools | `get_ticket`, `search_knowledge`, `get_metrics` | ✅ |
| IV. Planner → executor → critic loop | `resolveops/agents/graph.py` | ✅ |
| IV. Persistent state across turns | Postgres checkpointer, tested | ✅ |
| IV. Handling for tool failures, malformed JSON, loops, token caps | `tests/unit/test_agent.py` (10 tests) | ✅ |
| V. Accuracy vs Week 1 set, task completion, tool calls, cost, latency | `results/evaluation_report.md` | ✅ |
| V. Failure taxonomy (retrieval / reasoning / tool / hallucination) | `results/evaluation_report.md` §3 | ✅ |
| V. Tracing (OpenTelemetry) | Phoenix: 80/80 evaluation traces (`results/phoenix_trace_summary.json`) | ✅ |
| VI. Streamlit front end | `resolveops/ui/app.py`, 3 roles | ✅ |
| VI. **Containerised** | `Dockerfile`, `docker-compose.yml` written; **not built or run** (D-052) | 🟡 |
| VI. Rate limiting and caching | `resolveops/api/security.py`, tested | ✅ |
| VI. Prompt-injection tests against the corpus | `results/safety_report.md` §3.2 | ✅ |
| VI. PII handling, refusal behaviour | `results/safety_report.md` §3.4–3.5 | ✅ |
| VI. Human-in-the-loop boundary | approvals + no write tools, `results/safety_report.md` §3.1 | ✅ |
| Guardrail: ≤10 steps per query | `AGENT_MAX_GRAPH_STEPS`, `STEP_BUDGET_EXCEEDED` test | ✅ |
| Graded section "What did we do to compensate for a small model?" | `docs/technical_report.md` §8 | ✅ |

## Deliverables
| Deliverable | File | Status |
|---|---|---|
| Git repository with the full agent stack | this repo; 221 tests pass (`results/test_runs/phase5_pytest_summary.txt`) | ✅ (push to the course Git host: ⬜ team) |
| Trace dashboard showing real query executions | Phoenix, project `resolveops` | ✅ (take screenshots for the report: ⬜ team) |
| Evaluation report with failure taxonomy | `results/evaluation_report.md` | ✅ |
| 12-page technical report | `docs/technical_report.md` (Markdown; export to PDF: ⬜ team) | ✅ |
| 10-minute live demo | `docs/demo_script.md` (dry run the day before: ⬜ team) | ✅ script |
| Model card (extra) | `docs/MODEL_CARD.md` | ✅ |
| Six roles each contribute | `docs/TEAM_HANDOVER.md` | ✅ handover; ⬜ each member presents their section |

## Before submitting (team actions)
1. Each role owner reads their part of `docs/TEAM_HANDOVER.md` and runs its command.
2. Decide on Docker: install Docker Desktop or Colima, then `scripts/docker/export_db.sh && docker compose up --build`. Or state the gap as written.
3. Optional: `PHOENIX_ENABLED=true` in `.env` during the demo so live questions appear in Phoenix.
4. Export `docs/technical_report.md` to PDF (Mermaid diagrams render on GitHub/VS Code; take screenshots if your exporter doesn't).
5. Push the repository. **Check that `.env`, `other_docs/**/shared-embedding-key.txt` and `data/docker/` are not included** (`git ls-files`, `.gitignore`). Also decide whether `other_docs/personal/` and `other_docs/team_files/` should be in a shared repo.
6. Run the checks one last time:
```bash
.venv/bin/pytest -q && .venv/bin/python scripts/check_traceability.py
```
