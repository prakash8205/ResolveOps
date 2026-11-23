# Team handover: who owns what

The course requires six roles, and each member must be able to explain and run their part. This page gives every role:
- what it owns;
- the files to read first;
- the command to run;
- the numbers to quote, and where they come from;
- the open items.

Start with `docs/explainers/00-big-picture.md`, then your role's explainer.

**Ground rules for everyone:**
- Never show or commit `.env`.
- Every number you quote must trace to a file in `results/`.
- Use only the course model, with small samples (5–10 cases) before any full run.
- Log tokens: they go to `results/usage_log.csv` automatically.

Setup once: see `README.md`. Start everything with `scripts/dev.sh up`.

---

## 1. Domain spec & evaluation design
| | |
|---|---|
| Owns | What the copilot does and refuses (`docs/SPEC.md`), the 80-case gold set, scoring, refusal policy |
| Read first | `docs/SPEC.md`, `eval/README.md`, `eval/build_gold_set.py`, `resolveops/evaluation/scoring.py`, explainer `phase-1-week1-gate.md` |
| Run | `.venv/bin/pytest -q tests/unit/test_gold_and_scoring.py` (oracle answers score 100%) |
| Quote | 80 cases in 6 slices; frozen in `a53f464` before any agent code; SHA-256 `f28d443e…` (`eval/GOLD_SET.sha256`) |
| Open items | Decide in SPEC whether intake category = symptom or root cause (6 intake failures, evaluation report §4.3); build a **gold v2** of unseen cases to validate the deferred fixes |

## 2. Prompt engineering
| | |
|---|---|
| Owns | Strategies A / B / C + the constrained-decoding ablation; how the 8B model breaks |
| Read first | `resolveops/evaluation/prompts.py`, `strategies.py`, `harness.py`; `results/baseline_report.md` |
| Run | `.venv/bin/python -m resolveops.evaluation.harness --strategy A --limit 5 --run-id dev_A_<yourname>` (about 12k tokens) |
| Quote | A 0.588 · constrained 0.562 (JSON 0.988) · B 0.487 · C 0.588 at 2.9× cost; tracking 0.00 and SLA wrong 6/10 for every strategy |
| Open items | Severity rubric "judge from impact, not the reported field" (validate on gold v2) |

## 3. RAG / retrieval
| | |
|---|---|
| Owns | Corpus (545 documents, provenance, licences), chunking, BM25 + dense + RRF, reranker decision, citations |
| Read first | `resolveops/rag/` (`loaders`, `ingest`, `retrieve`, `experiment`), `data/corpus/PROVENANCE.csv`, `results/retrieval_report.md`, explainer `phase-2-rag.md` |
| Run | `.venv/bin/pytest -q tests/unit/test_rag.py`. No chat tokens; embeddings come from the cache |
| Quote | 256-token hybrid: Hit@5 0.964, MRR 0.941, hard MRR 0.825; the reranker lowered hard MRR to 0.670 and ranked a red-team document first |
| Open items | Option to quarantine flagged red-team chunks (safety report §4) |

## 4. Agent orchestration & tools
| | |
|---|---|
| Owns | LangGraph graph (guard → planner → tools → answer → critic), the 3 tools, state, error handling, step and token caps |
| Read first | `resolveops/agents/graph.py`, `tools.py`, `critic.py`, `schemas.py`; explainer `phase-3-agent.md` |
| Run | `.venv/bin/pytest -q tests/unit/test_agent.py tests/integration/test_agent_tools.py` (0 tokens) |
| Quote | ≤10 steps, 12k tokens per query, 1 revision; 10 failure-path tests; 0.62 tool calls per case |
| Open items | Wrong single-day window (5 cases), `current_priority` anchoring, plan rules for general questions (D-053) |

## 5. Observability & safety
| | |
|---|---|
| Owns | Tracing (Phoenix), failure taxonomy, injection / PII / refusal testing, critic safety rules |
| Read first | `resolveops/observability/`, `scripts/make_evaluation_report.py` (`bucket()`), `scripts/run_safety.py`, `results/evaluation_report.md` §3, `results/safety_report.md` |
| Run | `scripts/dev.sh up phoenix`, then open http://localhost:6006 (project `resolveops`). Safety dry run: `.venv/bin/python scripts/run_safety.py --run-id dev_<you> --ids S06 S13` (about 2k tokens) |
| Quote | Taxonomy 0 retrieval miss / 5 tool-call / 11 reasoning / 0 hallucination; safety v1 12/13 → v2 15/15 automatic checks, 0 side effects; 80/80 evaluation traces in Phoenix |
| Open items | S14 (paraphrased injected advice) not contained; switch `PHOENIX_ENABLED=true` for demo runs |

## 6. Front-end & deployment
| | |
|---|---|
| Owns | API (auth, roles, rate limit, cache, approvals, report), Streamlit UI, Docker, the demo |
| Read first | `resolveops/api/security.py`, `routes.py`, `resolveops/approvals.py`, `resolveops/ui/app.py`, `README.md`, `docs/demo_script.md`, explainer `phase-5-app-safety.md` |
| Run | `.venv/bin/pytest -q tests/integration/test_api_roles.py tests/integration/test_ui.py`; app at http://localhost:8501 |
| Quote | 18 role × endpoint tests; four-eyes approvals; ask 6/min per user; answer cache 5 min |
| Open items | **Install Docker or Colima and run `docker compose up --build` once** (D-052); optional "redirect edit requests to Propose an update" |

---

## Shared deliverables
| Deliverable | File | Lead |
|---|---|---|
| Repository with full agent stack | this repo | all |
| Trace dashboard with real runs | Phoenix (`results/phoenix_trace_summary.json`) | Observability |
| Evaluation report with failure taxonomy | `results/evaluation_report.md` | Domain spec + Observability |
| 12-page technical report | `docs/technical_report.md` | all (each owns their section) |
| 10-minute demo | `docs/demo_script.md` | Front-end |
| Model card | `docs/MODEL_CARD.md` | Observability & safety |

## Section ownership in the technical report
| § | Section | Role |
|---|---|---|
| 1–2 | Problem, architecture | Domain spec + Agent |
| 3 | Specification and gold set | Domain spec |
| 4 | Prompting baseline | Prompt engineering |
| 5 | Retrieval | RAG |
| 6 | Agent | Agent orchestration |
| 7 | Evaluation | Domain spec + Observability |
| 8 | **Compensating for a small model** | all; each row names its owner's evidence |
| 9 | Responsible AI | Observability & safety |
| 10–11 | Shipping, cost | Front-end & deployment |
