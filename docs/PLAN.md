# ResolveOps AI — Build plan and requirement traceability

Living document. Status: ✅ done · 🟡 partial · ⬜ planned. Updated at the end of every phase.
Source precedence: `docs/TRACK_B_BRIEF.md` (course, mandatory) > **`docs/SCOPE.md` (scope v2, 16-Nov-2026)** > build instructions > `docs/PRD.md` (our design).

> **Scope v2 is in force (D-034).** The plan was simplified. `docs/SCOPE.md` is the authoritative list of what
> will be built, and it overrides the diagram, layout and traceability rows below where they differ:
> 3 roles instead of 7; 3 agent tools; one approvals list; a preview-only daily summary; about 500 documents;
> chunking 256 vs 450; SMTP/Entra/Azure Monitor frozen as stubs. Rows below that mention cut features are
> marked "(v2: cut)" or "(v2: simplified)".

## 1. Architecture

```mermaid
flowchart TB
  subgraph UI["Streamlit app (role-based)"]
    U1[Support / Dev / QA / DM / PM / RM / Admin pages]
  end
  subgraph API["ResolveOps API (FastAPI)"]
    AUTH[Auth: local JWT now, Entra later<br/>role + project scope on every endpoint]
    APPR[Approval inbox + audit log]
    REP[Evening PM report<br/>SQL metrics -> LLM narrative -> critic number check]
  end
  subgraph AG["Agent layer (LangGraph)"]
    P[Planner] --> E[Executor] --> C[Critic]
    C -- "REVISE (max 1)" --> E
  end
  subgraph TOOLS["Tools (each checks role + project scope)"]
    T1[ticket lookup] --- T2[knowledge search] --- T3[SLA/metrics SQL] --- T4[QA test drafting]
  end
  subgraph CORE["Core clients (Phase 0)"]
    LLM["LLMClient<br/>gate · retries · budgets · JSON repair"]
    EMB["EmbeddingClient<br/>batch 16 · cache"]
    OBS["Logging · redaction · OTel"]
  end
  subgraph INT["integrations/ adapters (config-selected)"]
    WIS[WorkItemSource] & CRS[CodeRepoSource] & LS[LogSource] & NS[NotificationSender] & IDP[IdentityProvider]
  end
  RAG["RAG: BM25 + pgvector + RRF + cross-encoder reranker"]
  PG[("PostgreSQL 17 + pgvector<br/>bugs, events, chunks, checkpoints,<br/>approvals, audit, eval runs")]
  MOCK["devops_mock (FastAPI)<br/>Azure DevOps-shaped REST API<br/>+ Streamlit portal"]
  QWEN["Course chat API<br/>Qwen/Qwen3-8B"]
  BGE["Course embeddings API<br/>bge-small-en-v1.5"]
  PHX["Arize Phoenix<br/>trace dashboard"]

  U1 --> API --> AG
  E --> TOOLS
  T1 --> WIS --> MOCK
  T2 --> RAG --> PG
  T3 --> PG
  AG --> LLM --> QWEN
  RAG --> EMB --> BGE
  OBS --> PHX
  MOCK -- "service hook / polling" --> API
```

**Request path:** user → API (authenticate, authorize role+project) → load checkpointed state → Planner (typed plan JSON) → Executor (tools, ≤10 graph steps, token budget) → Critic (PASS / REVISE / REFUSE / HUMAN_REVIEW) → consequential actions become approval requests → response with citations + trace id.

## 2. Repository layout

| Path | Purpose | Phase |
|---|---|---|
| `resolveops/config.py` | Typed settings from `.env` (SecretStr for keys) | 0 ✅ |
| `resolveops/errors.py` | Typed error codes (PRD §6.1 error shape) | 0 ✅ |
| `resolveops/llm/` | `client.py` (only path to the model), `gate.py` (1 in-flight, ≤60/min), `tokens.py` (estimates, budgets), `json_utils.py` (think-strip, JSON extraction, schema hints), `usage.py` (token ledger) | 0 ✅ |
| `resolveops/embeddings/` | Batched, retried, disk-cached embeddings | 0 ✅ |
| `resolveops/observability/` | JSON logging, redaction, OpenTelemetry → Phoenix | 0 ✅ |
| `devops_mock/` | Mock Azure DevOps service (`app.py`, `store.py`, `wiql.py`, `hooks.py`), portal (`portal/`), deterministic seed (`seed.py`, `seed_catalog.py`) | 1a ✅ |
| `resolveops/integrations/` | Adapter interfaces (`base.py`), ADO REST client, code/log/mail/identity adapters, `factory.py`, `sync.py`, `state_mapping.py` | 1a ✅ |
| `resolveops/db/`, `resolveops/api/` | ResolveOps schema (bugs, bug_events, sync_state, webhook_inbox, users); API with service-hook receiver | 1a ✅ (API grows in 5) |
| `config/state_mapping.json` | ADO state → canonical status + categories | 1a ✅ |
| `data/seed/ground_truth.jsonl`, `data/mock_repo/` | Hidden per-bug truth for gold set; synthetic code for fix drafts | 1a ✅ |
| `eval/` | Gold set (`gold_set.jsonl`), retrieval labels, checksums | 1, 2 |
| `resolveops/evaluation/` | Harness, scorers, prompting strategies, failure taxonomy | 1, 4 |
| `resolveops/rag/` | Ingestion ledger, redaction, chunking, BM25/dense/hybrid, reranker | 2 |
| `resolveops/agents/` | LangGraph planner/executor/critic, tools, checkpointing | 3 |
| `resolveops/auth/`, `resolveops/api/` | Login, RBAC, approval inbox, REST API | 5 |
| `resolveops/ui/` | Streamlit role-based app | 5 |
| `resolveops/reports/` | Evening PM report | 5 |
| `results/` | Raw outputs of every experiment + `usage_log.csv` (numbers in reports must trace here) | all |
| `scripts/` | Runnable entry points (smoke tests, seeding, experiments) | all |
| `tests/` | `unit/` (offline, no tokens), `test_connectivity.py` (marker `connectivity`), later contract/role/safety suites | all |
| `docs/explainers/` | Teaching notes per phase | all |

## 3. Phases and gates

| Phase | Output | Gate |
|---|---|---|
| S | Machine setup, connectivity tests | ✅ 4/4 connectivity tests |
| 0 | Scaffold, clients, tracing, this plan | ✅ 33 unit tests + live smoke (`results/phase0_smoke.json`) |
| 1a | Mock DevOps portal + adapters + contract tests | ✅ 66 tests; contract 14/14 (isolated mock), 11 + 3 skipped (env target) |
| 1 | SPEC, 80-query gold set, 3 prompting strategies, baseline report | ✅ frozen `a53f464`; `results/baseline_report.md` |
| 2 | RAG + retrieval benchmark | ✅ sources approved by user; `results/retrieval_report.md` |
| 3 | LangGraph agents + tools | ✅ 10 failure-path tests + 5 tool/persistence tests; traces in Phoenix; dev run 8/10 |
| 4 | Full evaluation vs baseline | ✅ `results/evaluation_report.md` (0.800 vs 0.588) |
| 5 | (v2) 3-role UI + API, approvals list, daily summary preview, safety suites, Docker | per-role 403 tests; containers built and run once |
| 6 | Technical report, model card, demo script, handover | **Final STOP: every number traced to `results/`** |

## 4. Requirement traceability

### 4.1 Course brief (Track B) — mandatory
| # | Requirement | Satisfied by | Status |
|---|---|---|---|
| B1 | Written spec: what copilot does / refuses / correct answer | `docs/SPEC.md` | ✅ |
| B2 | 60–100 gold queries written before code | `eval/gold_set.jsonl` (80), `eval/GOLD_SET.sha256` | ✅ |
| B3 | ≥3 prompting strategies compared, document how the model breaks | `resolveops/evaluation/strategies.py`, `results/baseline_report.md` | ✅ |
| B4 | Week-1 gate: eval frozen + baseline before agent code | git history: freeze `a53f464` precedes any agent code | ✅ |
| B5 | RAG over 500–2,000 documents (v2: ~500) | `resolveops/rag/ingest.py`, `data/corpus/PROVENANCE.csv` (545 docs) | ✅ |
| B6 | Chunking experiments (v2: 256 vs 450 tokens) | `results/retrieval/summary.json`, `results/retrieval_report.md` | ✅ |
| B7 | Hybrid BM25 + dense | `resolveops/rag/retrieve.py` | ✅ |
| B8 | Reranker | `resolveops/rag/retrieve.py` (`Retriever.rerank`), measured in `results/retrieval_report.md` | ✅ |
| B9 | Citation-grounded answers | `Hit.citation` (`DOC-…#chunk@v1`), critic removes work-item citations not in the evidence; LLM grounding check for free-text tasks (`agents/critic.py`) | ✅ |
| B10 | Recall@k measured separately from answer quality | `eval/retrieval_set.jsonl`, `results/retrieval_report.md` | ✅ |
| B11 | ≥3 tools (v2: get_ticket, search_knowledge, get_metrics) | `resolveops/agents/tools.py` | ✅ |
| B12 | Planner → executor → critic loop | `resolveops/agents/graph.py`, `critic.py` | ✅ |
| B13 | Persistent state across turns | LangGraph Postgres checkpointer (`graph.postgres_checkpointer`), tested | ✅ |
| B14 | Handle tool failures, malformed JSON, loops, token caps | `graph.py` + `tests/unit/test_agent.py` (10 failure-path tests) | ✅ |
| B15 | Accuracy, completion, tool calls, cost, latency | `scripts/make_evaluation_report.py`, `results/evaluation_report.md` | ✅ |
| B16 | Failure taxonomy (retrieval/reasoning/tool/hallucination) | `results/evaluation_report.md` §3–4 | ✅ |
| B17 | Tracing (OpenTelemetry) | `observability/tracing.py` → Phoenix: agent.run, LLM, tool, retrieval spans | ✅ |
| B18 | Front-end (v2: 3 roles) | `resolveops/ui/app.py` (Streamlit, pages per role from `/api/v1/me`); `tests/integration/test_ui.py` | ✅ |
| B19 | Containerised | `Dockerfile`, `docker-compose.yml`, `scripts/docker/export_db.sh` written; **not built or run** (Docker not installed: user chose to skip for now, D-052) | 🟡 5 |
| B20 | Rate limiting and caching | per-user API rate limit + response cache `api/security.py` ✅; outbound gate `llm/gate.py` ✅; embedding cache ✅ | ✅ |
| B21 | Prompt-injection tests vs corpus | `eval/safety_set.jsonl` (doc + live ticket injection), `scripts/run_safety.py`, `results/safety_report.md` | ✅ |
| B22 | PII handling | `observability/redaction.py` (logs/traces/corpus), critic redaction; PII cases in `results/safety_report.md` §3.4 | ✅ |
| B23 | Refusal behaviour | `docs/SPEC.md`; gold G073–G080 + live S10–S13 (`results/safety_report.md` §3.5) | ✅ |
| B24 | Human-in-the-loop boundary (v2: one approvals list) | `resolveops/approvals.py`, `/api/v1/approvals`, four-eyes + stale-rev tests in `tests/integration/test_api_roles.py` | ✅ |
| B25 | ≤10 steps per query | `AGENT_MAX_GRAPH_STEPS` enforced in `graph.py` (`STEP_BUDGET_EXCEEDED`) | ✅ |
| B26 | "What we did to compensate for a small model" | `docs/technical_report.md` §8 (11 weakness → compensation → measured effect rows) | ✅ |
| B27 | Deliverables: repo, trace dashboard, eval report, 12-page report, 10-min demo | repo; Phoenix (`results/phoenix_trace_summary.json`); `results/evaluation_report.md`; `docs/technical_report.md`; `docs/demo_script.md`; `docs/MODEL_CARD.md`; traceability 32/32 (`scripts/check_traceability.py`); `docs/SUBMISSION_CHECKLIST.md` | ✅ |
| B28 | Six roles each contribute | `docs/TEAM_HANDOVER.md` (ownership, commands, numbers, open items per role) | ✅ handover · ⬜ team presents |

### 4.2 Build constraints (our hard rules)
| # | Constraint | Satisfied by | Status |
|---|---|---|---|
| H1 | All LLM calls to ONE endpoint from `.env` | `LLMClient` is the only OpenAI client in `resolveops/`; provider label in every usage row | ✅ |
| H2 | Ollama only if course endpoint down; never report its numbers | `LLM_PROVIDER=ollama` logs warning; `endpoint` column = `ollama_fallback` | ✅ |
| H3 | Token usage per run in `results/usage_log.csv` | `llm/usage.py`, `usage_run(...)` | ✅ |
| H4 | Thinking off + strip `<think>` | `LLM_DISABLE_THINKING`, `json_utils.strip_think` | ✅ |
| H5 | 1 in-flight request, ≤60 RPM, retries 2/4/8 s on 429/503 | `llm/gate.py`, `LLMClient.chat` | ✅ |
| H6 | ≤8,192 tokens in+out, ≤1,024 out | pre-call window check + clamp in `LLMClient.chat` | ✅ |
| H7 | Embeddings: ≤16/request, chunks <~450 tokens, retry, disk cache | `embeddings/client.py` | ✅ |
| H8 | Never log/commit secrets | `SecretStr`, redaction filter, `.gitignore` | ✅ |
| H9 | No invented results; raw outputs in `results/` | process rule; Final STOP audit | ongoing |
| H10 | Agents only draft; consequential actions need approval | agent has read-only tools; adapter write guard; approvals list with four-eyes rule (`resolveops/approvals.py`); critic rule 5 sends destructive operations to human review | ✅ |
| H11 | External systems only via config-selected adapters | `resolveops/integrations/factory.py` (`ADO_MODE`, `GIT_MODE`, `LOG_MODE`, `MAIL_MODE`, `AUTH_MODE`) | ✅ |
| H12 | Mock ADO portal mirroring ADO REST shapes + contract tests | `devops_mock/`, `tests/contract/test_work_item_source_contract.py`, `docs/SWITCH_TO_REAL_SYSTEMS.md` | ✅ |
| H13 | Local login (bcrypt + signed token), RBAC server-side, per-role 403 tests (v2: 3 roles; Entra stub only) | `resolveops/api/security.py`, `resolveops/api/routes.py`; 18-case role matrix in `tests/integration/test_api_roles.py` | ✅ |
| H14 | Pydantic validation of every model output, one repair, typed failure | `LLMClient.chat_json` | ✅ |
| H15 | Max 10 graph steps + per-query token budget | enforced in `agents/graph.py`, tested | ✅ |
| H16 | Docker only in Phase 5 | D-001 | ✅ |

### 4.3 PRD acceptance criteria touched so far
| AC | Evidence | Status |
|---|---|---|
| AC-01 ADO ingestion + deterministic status-history reconciliation | `resolveops/integrations/sync.py`; `tests/integration/test_mock_ado_and_sync.py::test_sync_full_then_idempotent` (closed count and reopen events reconcile to ground truth) | 🟡 (mock; real ADO pending access) |
| AC-07 event-window counts | `reports/metrics.py`; `/api/v1/report/daily` equals `daily_metrics` (`test_daily_report_numbers_equal_deterministic_metrics`) | ✅ |
