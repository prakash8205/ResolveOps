# Decision log

Short architecture decision records (ADR-style). Newest last.

| # | Date | Decision | Why | Alternatives rejected |
|---|---|---|---|---|
| D-001 | 2026-11-16 | Native Homebrew services for dev (Postgres, Ollama); Docker only in Phase 5 | 8 GB RAM; Docker Desktop VM reserves ~2 GB | Docker Compose for dev |
| D-002 | 2026-11-16 | PostgreSQL 17.12 + Homebrew pgvector 0.8.7 (changed from planned PG16, approved by user) | Homebrew pgvector bottle targets PG17/18 only; source build for PG16 did not complete. Phase 5 uses `pgvector/pgvector:pg17` | PG16 + source-built pgvector |
| D-003 | 2026-11-16 | Homebrew Python 3.11 + `.venv`, not Anaconda base | Isolation and reproducibility for teammates | Conda env |
| D-004 | 2026-11-16 | Use `bcrypt` directly for password hashing | passlib 1.7.4 unmaintained, incompatible with bcrypt 5 | passlib |
| D-005 | 2026-11-16 | Trust course self-signed CAs via `verify=<ca file>` | Keeps TLS verification on | `verify=False` |
| D-006 | 2026-11-16 | Embeddings auth = `Authorization: Bearer <key>` | Verified: `X-API-Key`/`api-key` return 401 | — |
| D-007 | 2026-11-16 | Always send `chat_template_kwargs.enable_thinking=False` and strip `<think>` defensively | Probe showed server returns no thinking in any mode (appears disabled server-side); sending the flag is harmless and protects us if the server config changes. Re-verify with a harder prompt in Week 1 baseline. | Rely on `/no_think` only |
| D-008 | 2026-11-16 | Log every LLM call's tokens to `results/usage_log.csv` | Shared group key; cost reporting | — |
| D-009 | 2026-11-16 | Streamlit UI (not React as in PRD §5) | Build instructions specify Streamlit; one language for a Python-new team; faster | React + FastAPI |
| D-010 | 2026-11-16 | Single `LLMClient` with own retry loop (SDK `max_retries=0`) | Course 2/4/8 s policy explicit + unit-tested; gate released during backoff | SDK retries, tenacity |
| D-011 | 2026-11-16 | Cross-process file-lock request gate (`data/.llm_request.lock`) | Enforces 1 in-flight + ≥1 s spacing for API, UI and eval processes without Redis | Redis queue; per-process lock only |
| D-012 | 2026-11-16 | Token estimation via tiktoken cl100k × 1.15 | Qwen tokenizer not available offline; over-estimate is safe; server usage is the accounting truth | Qwen tokenizer via HF download |
| D-013 | 2026-11-16 | `chat_json`: Pydantic validation → one repair call (error + compact schema hint) → `MalformedModelOutput` | PRD §5.2; bounded cost | unlimited repairs; no repair |
| D-014 | 2026-11-16 | Constrained decoding (`response_format=json_schema`) available per call, not forced | Server supports it (`results/phase0_smoke.json`); keep prompt-only path so Week 1 can measure the difference | always on |
| D-015 | 2026-11-16 | Embedding cache in SQLite, vectors stored/returned as float32 | No extra service; bit-identical fresh vs cached vectors | Postgres table; float64 |
| D-016 | 2026-11-16 | Plain OpenTelemetry SDK + OTLP/HTTP → Phoenix; Phoenix started only when needed (~420 MB RSS) | Vendor-neutral; RAM | phoenix.otel helper; always-on Phoenix |
| D-017 | 2026-11-16 | Mock ADO mirrors real REST contract (7.1 paths, field names, PAT Basic, error bodies, `revisedDate` quirk) | One client (`AdoRestWorkItemSource`) for mock and real; switch = `.env` | simplified custom API; in-process fake |
| D-018 | 2026-11-16 | Mock stores fields as JSONB keyed by ADO reference names, own schema `ado_mock` in same Postgres | verbatim API output; RAM; boundary kept by REST-only access | column-per-field; second DB server |
| D-019 | 2026-11-16 | Custom mock Bug process: New, Triaged, Active, Resolved, In QA, QA Verified, Closed, Removed; mapped via `config/state_mapping.json` | Supports PRD lifecycle; shows real-org mapping path | Agile defaults only |
| D-020 | 2026-11-16 | Deterministic seed (RNG 20261116, window 05-Oct→13-Nov-2026 18:00 IST) with hidden ground truth file | Stable gold answers and counts; copilot cannot see answers | random/real-time seed |
| D-021 | 2026-11-16 | Webhook = signal only; receiver re-reads item via adapter; polling fallback; events keyed `project:id:rev:field` | Robust to partial/duplicate/out-of-order hooks | trusting payload |
| D-022 | 2026-11-16 | Event time = `System.ChangedDate` of the revision (never `revisedDate`) | Real ADO `revisedDate` is supersede time / 9999 sentinel | revisedDate |
| D-023 | 2026-11-16 | Writes off by default (`ADO_ALLOW_WRITES=false`) and require approval id in adapter | HITL enforced at the last layer | UI-only checks |
| D-024 | 2026-11-16 | SMTP, Azure Monitor, Entra as documented stubs | Out of scope / no real e-mails; interfaces + docs ready | implementing now |
| D-025 | 2026-11-16 | Backlog = items not in closed/removed categories (resolved-but-not-closed still counts) | Matches PRD "open at window end"; to confirm in SPEC | open-category only |
| D-026 | 2026-11-16 | Deterministic scoring only (concept groups, exact fields, exact counts); no LLM-as-judge | Only one ≤8B model allowed; a weak judge adds noise and cost; deterministic = reproducible | Qwen3-8B as judge |
| D-027 | 2026-11-16 | Gold contexts frozen inside gold_set.jsonl | Baseline reproducible even if the DB changes | building context at run time |
| D-028 | 2026-11-16 | SLA clock uses current ADO Priority (contractual); suggested severity is separate | PRD: never override contractual priority | SLA by suggested severity |
| D-029 | 2026-11-16 | Severity slice balanced (5 within SLA/at risk, 5 breached); 4 cases where reported severity ≠ policy | Avoid a "always breached" shortcut | random sample (8/10 breached) |
| D-030 | 2026-11-16 | Baseline per-case token budget 40k (agents later use AGENT_QUERY_TOKEN_BUDGET) | Measure natural cost of strategies, esp. self-consistency | 12k cap |
| D-031 | 2026-11-16 | Thinking mode dropped as an experiment variable | `results/phase1_thinking_probe.json`: enable_thinking true/false give identical output (no `<think>`, no reasoning field) — server-side disabled. Step-by-step reasoning is covered by strategy B | 2× runs with thinking on/off |
| D-032 | 2026-11-16 | Strategies: A few-shot structured (T=0), B sub-question decomposition (2 calls), C self-consistency k=3 at T=0.7 with field-wise majority vote / medoid; plus A_constrained ablation (json_schema decoding) | Brief requires ≥3 strategies; constrained decoding is the track's "core engineering" lever | CoT-in-one-call (not separable from B on this server) |
| D-033 | 2026-11-16 | Metrics prompts state the required value keys (format only) | Otherwise key naming, not counting, would dominate errors | free-form keys |
| D-034 | 2026-11-16 | **Scope v2 (simplified)** - see `docs/SCOPE.md`: 3 roles (Support, Developer scoped to Alpha, Manager); 3 agent tools (get_ticket, search_knowledge, get_metrics); one approvals list; daily summary as preview only; ~500-doc corpus; chunking 256 vs 450 (15% overlap); SMTP/Entra/Azure Monitor/git frozen as stubs; shorter explainers | User request: avoid an over-complicated design; every course-brief requirement is kept | Original 7-role, multi-tool, send-workflow scope |
| D-035 | 2026-11-16 | Agent retrieval = 256-token chunks + hybrid (BM25 + dense, RRF k=60), top 5, ACL before ranking; reranker implemented but off by default | `results/retrieval_report.md`: best MRR overall (0.941) and on hard set (0.825); reranker lowered hard MRR and ranked a red-team doc first | 450 dense; hybrid + rerank |
| D-036 | 2026-11-16 | Phase 4 comparison baseline = strategy A | Ties C on accuracy (0.588) at about 1/3 of the tokens (`results/baseline_report.md`) | C |
| D-037 | 2026-11-16 | Retrieval set includes 16 hand-written paraphrase ("hard") queries | Template-derived bug queries are near-ceiling for every method | template queries only |
| D-038 | 2026-11-16 | Chunk sizes measured in bge-small's own tokenizer | Server rejects > 512 tokens; GPT-tokenizer estimates under-count code-heavy text | cl100k estimate × 1.15 |
| D-039 | 2026-11-16 | Corpus: 440 public (k8s 120, Azure 150, PostgreSQL 80, OWASP 90) + 105 synthetic (85 incident notes, 15 runbooks, 5 red-team); docs capped at 4,000 tokens | Approved source list (docs/CORPUS_PROPOSAL.md); embedding cost | 2,000 docs |
| D-040 | 2026-11-16 | Agent = guard (code) → planner (LLM, constrained JSON + plan rules) → tools → answer (LLM) → critic (code + LLM grounding for free-text tasks) → finalize; 1 revision max | Brief requires planner/executor/critic; Week 1 showed which parts the 8B model cannot be trusted with | free-form ReAct loop |
| D-041 | 2026-11-16 | Critic overwrites numbers, SLA status, owner team, escalate, component and missing fields with tool/ticket facts, and logs each correction | PRD: metrics never from LLM guessing; baseline tracking 0.00 and SLA 6/10 wrong | ask the model to retry |
| D-042 | 2026-11-16 | Project scope enforced in code twice (guard before any LLM call + inside each tool) | Baseline G077 leaked out-of-scope data despite the prompt rule | prompt-only rule |
| D-043 | 2026-11-16 | Agent evaluated with the same frozen context, task type and caller as the baseline, plus tools; intake tickets fetched "as of" filing time | Fair comparison; prevents peeking at later ticket states | tools-only inputs |
| D-044 | 2026-11-16 | Hallucination check for the agent counts IDs in tool results as evidence | Citing an ID the model was shown is not a hallucination | context-only check |
| D-045 | 2026-11-16 | No rules added to force category labels (G001, G071) | Would overfit the gold set; label ambiguity is reported instead | keyword rules per category |
| D-046 | 2026-11-16 | Phase 4 official result = agent at 7d07f29 on frozen gold v1 (accuracy 0.800 vs 0.588); identified fixes (single-day window, severity anchoring, label definition) NOT applied or re-run on the same 80 cases | Avoid tuning on the test set; fixes to be validated on unseen cases / gold v2 | iterate until the score improves |
| D-047 | 2026-11-16 | Failure taxonomy rules: tool_call_error includes metrics calls with wrong arguments; retrieval_miss = RCA/fix case without a same-defect incident note in search hits; baseline failures limited to reasoning/hallucination | Baseline had no tools; the critic copies tool values, so a wrong final count means a wrong call | — |
