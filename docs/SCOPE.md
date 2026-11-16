# ResolveOps AI — Final scope (v2, simplified)

Agreed 16-Nov-2026. This is the single reference for **what we will build**. It replaces the broader
scope in the original build instructions and PRD wherever they differ. Everything the course brief
(`docs/TRACK_B_BRIEF.md`) requires is kept. The cuts only remove our own extras.

## 1. The product in one paragraph
ResolveOps is a **production-bug copilot** for a support team. A user logs in as Support, Developer or
Manager and asks questions in plain English. Examples: "triage WI-1147", "why is WI-1094 failing?", "how
many Alpha bugs were fixed today?". An agent built on the course's Qwen3-8B model plans the work, uses
three tools (look up the ticket, search the knowledge base, compute metrics), checks its own answer,
and replies with citations. It never changes anything by itself: a proposed ticket update goes to a
**Pending approvals** list that a Manager approves or rejects. Bugs come from our mock Azure DevOps,
which can be swapped for the real one by editing `.env`.

## 2. What we will build

### 2.1 Already built (no further work)
| Piece | Where | Status |
|---|---|---|
| Machine setup, pinned dependencies, connectivity tests | `requirements.txt`, `tests/test_connectivity.py` | ✅ |
| Model client: 1 request at a time, retries, token budget, JSON validation + repair | `resolveops/llm/` | ✅ |
| Embeddings client with cache | `resolveops/embeddings/` | ✅ |
| Mock Azure DevOps (API, portal, 150 seeded bugs, hidden answer key) | `devops_mock/` | ✅ |
| Adapters + sync + contract tests (switch to real ADO via `.env`) | `resolveops/integrations/`, `docs/SWITCH_TO_REAL_SYSTEMS.md` | ✅ |
| Spec, deterministic SLA/metrics code, frozen 80-case gold set | `docs/SPEC.md`, `resolveops/domain/`, `resolveops/reports/metrics.py`, `eval/` | ✅ |
| SMTP / Azure Monitor / Entra / git stubs | `resolveops/integrations/` | frozen as is: documented, not extended |

### 2.2 Still to build
| # | Component | What exactly | Done when |
|---|---|---|---|
| 1 | **Baseline report** | Strategies A, B and C (+ constrained-decoding ablation) on 80 cases; how the small model breaks, with real examples | `results/baseline_report.md` written from `results/` files |
| 2 | **Knowledge base (RAG)** | about **500 documents** from 1–2 public, permissively licensed sources (list approved by you first), plus our synthetic runbooks if needed. Provenance ledger, secret/PII redaction, chunking, embeddings in pgvector, BM25 | 500+ docs indexed with source and licence recorded |
| 3 | **Retrieval experiment** | Chunk size **256 vs 450 tokens** (15% overlap). Retrievers: **BM25 vs dense vs hybrid (RRF) vs hybrid + reranker**. About 40 labelled retrieval queries; Recall@5, Recall@10, MRR | `results/retrieval_report.md`; best config chosen |
| 4 | **Agent** | LangGraph **Planner → Executor → Critic** with **3 tools**: `get_ticket` (via WorkItemSource), `search_knowledge` (best retrieval config), `get_metrics` (deterministic counts + SLA). State saved in Postgres; ≤10 steps; per-query token budget; tool-failure, bad-JSON and loop handling; critic returns PASS / REVISE (once) / REFUSE / HUMAN_REVIEW | agent tests green; traces visible in Phoenix |
| 5 | **Evaluation** | Agent on the same 80 gold cases vs the best baseline strategy: accuracy, task completion, tool calls, tokens, p50/p95 latency, JSON validity, failure taxonomy (retrieval miss / reasoning / tool error / hallucination) | `results/evaluation_report.md` |
| 6 | **API** | FastAPI: `POST /login`, `POST /ask`, `GET /bugs`, `GET/POST /approvals`, `GET /report/daily` (+ existing ADO hook). Role check on each endpoint, per-user rate limit, response cache | per-role tests pass (allowed → 200, forbidden → 403) |
| 7 | **UI** | One Streamlit app with a simple login and **3 roles** (pages below) | demo script runs end to end |
| 8 | **Daily summary** | Dashboard page: deterministic counts (raised/fixed/closed/reopened/backlog) + a short LLM summary whose numbers are checked by code. Preview only, no sending | numbers in the summary always equal the computed counts |
| 9 | **Safety tests** | Prompt-injection (tickets + knowledge docs), PII, refusal suites; the human approval boundary | `results/safety_report.md` |
| 10 | **Docker** | One `Dockerfile` + `docker-compose.yml` (Postgres + pgvector, API, UI, mock ADO); built and run once, then stopped | containers start and the demo runs |
| 11 | **Write-ups** | 12-page technical report (incl. "what we did to compensate for a small model"), model card, 10-minute demo script, team handover, big-picture explainer | final number-traceability check passed |

### 2.3 Users and pages (3 roles)
| Role (demo user) | Projects | Pages | Can do |
|---|---|---|---|
| **Support** (`support.engineer`) | Alpha, Beta | Ask Copilot, Bugs | ask triage questions, see bugs and triage suggestions |
| **Developer** (`developer`) | **Alpha only** (shows project scoping) | Ask Copilot, Bugs | RCA, fix ideas; propose a ticket update (goes to approvals) |
| **Manager** (`manager`) | Alpha, Beta | Ask Copilot, Bugs, Approvals, Dashboard | approve/reject proposed updates; view metrics and the daily summary |

Login is local (bcrypt passwords from `.env` and a signed session token). Access is checked in the API, not just
hidden in the UI. Example: the Developer asking about a Beta bug gets refused. An approved update is
written to the mock ADO only after approval, through the existing approval-gated adapter.

## 3. What we are NOT building (cut from the original plan)
| Cut | Replaced by |
|---|---|
| 7 roles, separate UIs for QA, Release Manager, Project Manager, Admin | 3 roles; Manager covers delivery/PM/approval duties |
| Entra ID login, SMTP sending, Azure Monitor logs | Documented stubs only (`docs/SWITCH_TO_REAL_SYSTEMS.md`) |
| QA-drafting, release-impact and fix-draft **tools** | The agent can still answer these from ticket + knowledge; evaluated on the gold set |
| Report send workflow (recipients, approval, delivery audit) | Preview on the dashboard only |
| 2×2 chunking grid, 2,000-document corpus | 2 chunk sizes, about 500 documents |
| Approval routing per role, full audit model | One approvals list (who, what, when, decision, reason) |
| Admin page for integration settings and eval runs | `GET /health` shows a safe config summary; eval runs via CLI |
| Long 9-section explainer per phase | Shorter explainers (what, why, how, key files, examiner Q&A) |

## 4. Architecture (v2)
```mermaid
flowchart LR
  U["Streamlit UI<br/>Support · Developer · Manager"] --> API["FastAPI<br/>login · role check · rate limit · cache"]
  API --> G["Agent (LangGraph)<br/>Planner → Executor → Critic"]
  G --> T1["get_ticket"] --> ADO["Mock Azure DevOps<br/>(swap via .env)"]
  G --> T2["search_knowledge"] --> R["Hybrid RAG<br/>BM25 + pgvector + reranker"]
  G --> T3["get_metrics"] --> M["Deterministic SQL metrics + SLA"]
  G --> LLM["Qwen3-8B<br/>(course endpoint only)"]
  API --> AP["Approvals list"] --> ADO
  G -.-> PX["Phoenix traces"]
  R --> PG[("PostgreSQL 17 + pgvector")]
  M --> PG
  AP --> PG
```

## 5. Remaining phases and checkpoints
| Phase | Content (from §2.2) | Checkpoint |
|---|---|---|
| 1 (finishing) | #1 baseline report | Phase 1 summary, then wait for "continue" |
| 2 RAG | #2, #3 | **STOP before ingesting**: you approve the document source list |
| 3 Agent | #4 | end-of-phase summary |
| 4 Evaluation | #5 | end-of-phase summary |
| 5 Ship | #6, #7, #8, #9, #10 | Docker install needs your OK / password prompt |
| 6 Write-ups | #11 | **Final STOP**: every number traced to `results/` on the course endpoint |

## 6. Team ownership (6 course roles)
| Course role | Owns |
|---|---|
| Domain spec & eval | `docs/SPEC.md`, `eval/` (gold set, concepts), evaluation report |
| Prompt engineering | `resolveops/evaluation/prompts.py`, `strategies.py`, baseline report |
| RAG / retrieval | knowledge base, retrieval experiment, citations |
| Agent orchestration & tools | LangGraph graph, 3 tools, state, error handling |
| Observability & safety | Phoenix tracing, failure taxonomy, safety tests |
| Front-end & deployment | Streamlit UI, API, approvals, Docker, demo |

## 7. Shared-key budget
- **Spent:** about 0.4M tokens so far, mostly the baseline. The ledger is `results/usage_log.csv`.
- **To finish the baseline:** strategies B and C, about 0.9M tokens.
- **Rest of the project (estimate):**
  - retrieval experiment: about 0 tokens (embeddings only, cached);
  - agent development on 5–10 cases: about 0.1M;
  - full agent evaluation: about 0.6–0.9M;
  - safety suite: about 0.1M.
- All reported numbers come from the official course endpoint.
