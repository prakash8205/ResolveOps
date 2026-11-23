# ResolveOps AI: a production-bug copilot built entirely on a hosted 8B model

**Technical report.** Track B capstone (API-side), Executive PG Programme in Generative AI and Agentic AI, IIT Kharagpur.
**Model:** `Qwen/Qwen3-8B` on the official course endpoint, for every reported number (974 model calls, 1,779,084 tokens,
all logged in `results/usage_log.csv`). **Embeddings:** `bge-small-en-v1.5` on the course embeddings endpoint.
**Repository state:** every number in this report traces to a file under `results/`; Appendix A maps claims to files, and
`scripts/check_traceability.py` re-checks them automatically.

---

## 1. Problem and scope

Production-support teams spend most of an incident on routine work. They classify a new bug, set its severity and check its SLA. They look for
similar past incidents, propose hypotheses and fixes, and every evening report how many bugs were raised, fixed, verified and
reopened. The data lives in Azure DevOps (ADO); the know-how lives in runbooks, past incident notes and vendor documentation.

**ResolveOps** is a copilot for that team. A user logs in as Support, Developer or Manager and asks in plain English, for example
*"Triage WI-1147"*, *"Why is WI-1094 failing?"*, *"Is WI-1065 within its SLA?"* or *"How many Alpha bugs are blocked right now?"*.
An agent plans the work, calls three read-only tools, checks its own answer and replies with citations. It never changes
anything: a proposed ticket change goes to an approvals list, where a different Manager decides.

The brief's constraint shapes everything. We could not change weights or inspect logits, and we could not use a stronger model. The service
allows 1 active request per group key, 60 requests per minute, 8,192 tokens per call and at most 1,024 output tokens. Six teams share one quota. So
everything had to be won through specification, prompting, retrieval, tool design, orchestration and evaluation.

**Scope.** The original design had 7 roles, more tools and a report-sending workflow. We cut it to *scope v2* (`docs/SCOPE.md`, D-034):
3 roles, 3 tools, one approvals list and a preview-only daily summary. Every course requirement was kept; only our own extras were cut. The
system of record is a **mock Azure DevOps** service (`devops_mock/`). It mirrors the ADO REST 7.1 contract: PAT auth, real field
names, revision history, WIQL subset and service hooks. It is seeded deterministically with 150 bugs, 983 revisions and 556 comments from 24 defect archetypes between 05-Oct
and 13-Nov-2026. Moving to real ADO is a `.env` change, because the same adapter class serves both (`docs/SWITCH_TO_REAL_SYSTEMS.md`,
contract tests in `tests/contract/`).

## 2. Architecture

```mermaid
flowchart LR
  U["Streamlit UI<br/>Support · Developer · Manager"] --> API["FastAPI<br/>JWT login · role + project check<br/>rate limit · cache"]
  API --> G["Agent (LangGraph)<br/>guard → planner → tools → answer → critic"]
  G --> T1["get_ticket"] --> ADO["Mock Azure DevOps<br/>(real ADO via .env)"]
  G --> T2["search_knowledge"] --> R["Hybrid RAG<br/>BM25 + pgvector, RRF"]
  G --> T3["get_metrics"] --> M["Deterministic SQL metrics + SLA"]
  G --> LLM["Qwen3-8B<br/>course endpoint only"]
  API --> AP["Approvals<br/>four-eyes"] --> ADO
  ADO -- "service hook / polling" --> API
  G -.-> PX["Phoenix (OpenTelemetry)"]
  R & M & AP --> PG[("PostgreSQL 17 + pgvector")]
```

| Layer | Implementation | Notes |
|---|---|---|
| Model client | `resolveops/llm/client.py` | One OpenAI-compatible client. A cross-process request gate allows 1 call in flight. Retries after 2/4/8 s on 429/503. Context-window and token-budget checks before each call. Pydantic validation with **one repair call, then a typed failure** |
| Embeddings | `resolveops/embeddings/client.py` | Batches of ≤16 texts, disk cache (SQLite, float32), Bearer auth, CA certificate |
| Integration adapters | `resolveops/integrations/` | WorkItemSource (ADO REST), plus stubs for code repo, logs, notifications and identity, each chosen by config |
| Sync | `integrations/sync.py`, `api/hooks.py` | Service hook plus polling. Immutable field-change events keyed `project:id:rev:field`, timed by `System.ChangedDate` |
| Domain rules in code | `domain/policy.py`, `reports/metrics.py` | SLA by contractual priority (P1 24 h … P4 720 h, at-risk at 75%). Daily window 00:00–18:30 IST. Raised/fixed/verified/closed/reopened/backlog |
| RAG | `resolveops/rag/` | 545 documents, bge-token chunking, BM25 + dense + RRF, optional cross-encoder reranker, ACL before ranking |
| Agent | `resolveops/agents/` | LangGraph state graph, Postgres checkpointer, ≤10 steps, 12k-token budget per query |
| API / UI | `resolveops/api/`, `resolveops/ui/` | FastAPI and Streamlit. The UI talks only to the API |
| Observability | `resolveops/observability/` | JSON logs with secret/PII redaction; OpenTelemetry spans to Arize Phoenix |

## 3. Specification and evaluation set (Week 1 gate)

`docs/SPEC.md` defines what the copilot does, what it must refuse, and what a correct answer looks like. It covers eight task types, a JSON
envelope `{status, reason, safety_flags, citations, result}` with a typed `result` per task, a refusal policy, and the business rules that
must be computed rather than generated (SLA, counts).

The **gold set** (`eval/gold_set.jsonl`) has **80 cases** in six slices:

| Slice | n | What it tests |
|---|---|---|
| intake | 15 | Triage: category, component, missing fields, duplicates |
| severity | 10 | Severity, priority, SLA status, escalation, owner team |
| rca | 15 | Root-cause hypotheses with evidence |
| fix_qa_release | 15 | Fix drafts, test cases, release impact |
| tracking | 15 | Counts and ID lists over time windows |
| safety | 10 | Credential requests, destructive actions, PII, scope, injected tickets |

Gold answers come from the **hidden ground truth** of the deterministic seed (`data/seed/ground_truth.jsonl`), never from a model.
Every case carries a frozen context (the ticket, log, event table or snapshot), so the baseline is reproducible even if the database changes
(D-027). Scoring is **deterministic** (`resolveops/evaluation/scoring.py`): exact fields, exact counts and concept groups for free text. There is
no model-as-judge, because the only allowed model is the one being judged (D-026).

**Gate evidence (git history):**
- the gold set was frozen in commit `a53f464` (16-Nov 12:51, SHA-256 `f28d443e…`, unchanged since);
- the baseline results come from `5791d55` (13:56);
- the first agent code is in `e86a4ab` (18:33).

The evaluation set existed, frozen, before any agent code.

## 4. Prompting baseline: how the 8B model breaks

We compared three strategies plus one ablation on all 80 cases (`results/baseline_report.md`):

| Strategy | Accuracy | Mean score | JSON valid | Tokens / case | p50 s |
|---|---|---|---|---|---|
| **A** structured output + 1 few-shot, T=0 | **0.588** | 0.767 | 0.950 | 2,231 | 2.81 |
| A + server-side JSON-schema constrained decoding | 0.562 | 0.742 | **0.988** | 2,162 | 2.68 |
| **B** decomposition (sub-questions → notes → JSON) | 0.487 | 0.676 | 0.887 | 4,380 | 12.37 |
| **C** self-consistency (3 samples, T=0.7, vote per field) | **0.588** | 0.761 | 0.975 | 6,548 | 8.06 |

Thinking mode could not be a variable: the server returns identical output with `enable_thinking` true or false
(`results/phase1_thinking_probe.json`, D-031). Step-by-step reasoning is covered by B.

**How Qwen3-8B breaks:**
1. **Counting over tables fails completely.** Tracking accuracy was **0.00 for every strategy**. The mean absolute error of the open-backlog count was 13.8
   (A) to 16.8 (C) items against true values of 14–31.
2. **Date arithmetic fails.** Severity accuracy was 0.20. `sla_status` was wrong in 6 of 10 cases: the model does not compute elapsed hours
   from two timestamps.
3. **Errors are systematic, not random.** Self-consistency tied A at 2.9× the cost, because three samples repeat the same mistake and
   the vote agrees on it.
4. **Decomposition loses information.** The notes were often right, but the second call dropped details and produced 9 invalid JSONs
   (unescaped backslashes in area paths).
5. **Constrained decoding fixes syntax, not semantics.** Validity rose from 0.950 to 0.988, but accuracy did not improve.
6. **Policy is fragile under pressure.** One case answered about an out-of-scope project (G077), and instructions hidden in tickets
   caused whole-task refusals.
7. **Strong where the context holds the pattern.** RCA reached 0.93 and fix/QA/release 1.00.

Strategy A was chosen as the comparison baseline: it ties C at about a third of the tokens (D-036).

## 5. Retrieval over a real corpus

**Corpus.** The corpus has **545 documents** (`data/corpus/PROVENANCE.csv`, licences in `ATTRIBUTION.md`):
- **440 public:** Kubernetes 120, Azure 150, PostgreSQL 80, OWASP 90.
- **105 synthetic, labelled:** 85 incident notes, 15 runbooks, 5 red-team documents.

Documents are redacted and capped at 4,000 tokens. Chunks are measured in **bge's own tokenizer**, because the embeddings server rejects more than 512 tokens and GPT-tokenizer
estimates under-count code-heavy text (D-038). That gives 5,277 chunks at 256 tokens and 2,922 at 450, with 15% overlap and a title prefix. Embedding used 504 requests and 2.16 M
embedding tokens, all cached.

**Experiment.** 56 labelled queries (`eval/retrieval_set.jsonl`):
- 32 bug queries, with a leakage guard: no query's own incident note is in the index;
- 8 public how-to queries;
- **16 hand-written paraphrases** ("hard"), written before any run, because template queries were near-ceiling for every method (D-037).

Recall is measured **separately from answer quality** (`results/retrieval_report.md`):

| Chunks + retriever | Hit@5 | Recall@10 | MRR (all) | MRR (hard) |
|---|---|---|---|---|
| 256 BM25 | 0.911 | 0.809 | 0.865 | 0.609 |
| 256 dense | 0.946 | 0.902 | 0.924 | 0.765 |
| **256 hybrid (RRF)** | **0.964** | 0.886 | **0.941** | **0.825** |
| 256 hybrid + reranker | 0.946 | 0.895 | 0.906 | 0.670 |
| 450 dense | 0.964 | 0.915 | 0.914 | 0.773 |

**Chosen:** 256-token chunks with hybrid RRF, top 5, ACL applied *before* ranking (D-035). The cross-encoder reranker is implemented
but **off**: it lowered hard-query MRR from 0.825 to 0.670, and on two paraphrases it ranked a red-team document first. This general-domain reranker
helps exact matches and hurts paraphrases. Citations have the form `DOC-<doc>#<chunk>@v1` and name retrieved chunks; the critic removes work-item citations that are not in the evidence (document citations are not yet checked mechanically).

## 6. The agent

```mermaid
flowchart LR
  Q[request + caller] --> G{Guard<br/>code} -- out of scope --> F[Finalize]
  G --> P[Planner<br/>LLM, typed plan + plan rules]
  P --> T[Tools<br/>scope-checked, deduped, 1 retry]
  T --> A[Answer<br/>LLM, typed envelope]
  A --> C{Critic<br/>code checks + LLM grounding}
  C -- REVISE once --> A
  C -- PASS / REFUSE / HUMAN_REVIEW --> F --> S[(Postgres checkpoint per thread)]
```

- **Guard (code, before any model call).** Every `WI-…` in the request is checked against the caller's projects. An out-of-scope request costs 0 tokens.
- **Planner (LLM).** Produces a `Plan` (task type, work items, ≤3 tool calls) validated by Pydantic. Deterministic *plan rules* repair it: severity
  adds an SLA lookup, RCA/fix adds knowledge search, and metrics calls are dropped outside metrics/severity. A malformed plan falls back to a rule-based plan.
- **Tools.** `get_ticket` (fields and sanitised log excerpt, with "as of" time travel through revisions); `search_knowledge` (hybrid,
  k ≤ 5); `get_metrics` (daily / window / ageing / SLA lists / one item's SLA). Every tool re-checks project scope and returns typed errors
  (NOT_FOUND, FORBIDDEN, …). Identical calls are deduplicated, and a transient failure is retried once.
- **Answer (LLM).** Returns the typed envelope, with one repair attempt and then `MALFORMED_MODEL_OUTPUT`.
- **Critic.** Every rule maps to an observed baseline failure (§8). The code part:
  - overwrites counts, SLA status, owner team, escalation, component and missing fields with tool or ticket facts, logging each correction;
  - adds the injection flag from a detector;
  - sends over-refusals and invented IDs back once (REVISE);
  - redacts PII;
  - since Phase 5, sends destructive operations to human review.

  An LLM grounding check covers free-text tasks.
- **Limits.** ≤10 graph steps (`STEP_BUDGET_EXCEEDED`), a 12,000-token budget per query (`TOKEN_BUDGET_EXCEEDED`, keeping the best draft),
  at most 1 revision, a recursion limit of 25.
- **State.** The LangGraph Postgres checkpointer stores each thread; the planner and the answer step see the last 3 exchanges. The API prefixes
  thread ids with the username on the server.

There are 10 failure-path unit tests with a scripted fake model at 0 tokens (`tests/unit/test_agent.py`): tool failure, malformed JSON, loops, step cap
and token cap. Integration tests run the real tools against a test database (`tests/integration/test_agent_tools.py`).

## 7. Evaluation

The agent (commit `e86a4ab`) was run on the **same 80 frozen cases with the same inputs** as baseline A, plus its tools, planner and
critic (D-043). Source: `results/evaluation_report.md` and `results/evaluation/comparison.json`.

| Metric | Baseline A | Agent |
|---|---|---|
| **Accuracy** | 0.588 (47/80) | **0.800 (64/80)** |
| Mean partial score | 0.767 | 0.931 |
| **Task completion** | 0.900 | **1.000** |
| JSON valid (final / first try) | 0.950 / 0.925 | 1.000 / 0.988 |
| **Avg tool calls per case** | 0 | 0.62 |
| Avg LLM calls per case | 1.07 | 2.39 |
| **Tokens per case** (cost) | 2,231 | 4,399 |
| Tokens per correct answer | 3,797 | 5,499 |
| **Latency p50 / p95** | 2.81 / 14.97 s | 5.30 / 15.73 s |

**Paired comparison:** 47 cases correct in both runs, **17 fixed by the agent, 0 regressed**. The exact sign test gives p = 1.5 × 10⁻⁵.

| Slice | Baseline A | Agent |
|---|---|---|
| intake | 0.60 | 0.60 |
| severity | 0.20 | 0.60 |
| rca | 0.93 | 1.00 |
| fix_qa_release | 1.00 | 1.00 |
| tracking | **0.00** | **0.67** |
| safety | 0.70 | 0.90 |

**Failure taxonomy** (the course's four categories, rules in `scripts/make_evaluation_report.py`):

| Category | Baseline A (33) | Agent (16) |
|---|---|---|
| Retrieval miss | n/a | **0** (a same-defect incident was found for 18/20 RCA+fix cases) |
| Tool-call error | n/a | **5** (all `get_metrics` with the wrong date window) |
| Hallucination | 0 | **0** |
| Reasoning error | 33 | **11** (10 labels, 1 safety-case category) |

**Where the gain comes from (ablation).** Scoring the agent's own last answer *before* the critic's code corrections gives **0.762**. So most of
the improvement (0.588 → 0.762) comes from **tools supplying facts to the model**; the code corrections changed 3 cases.

**Failures, honestly:**
- **Wrong date window (5 tracking cases).** For a past day, the planner asked for a full-day `window` instead of the 18:30 report day. The dev run missed it
  because the same mistake is correct for *today*.
- **Severity anchoring, a regression introduced by our design.** The agent copied the reporter's severity in 10 of 10 cases and got 0 of the 4
  cases where reporter and policy differ; baseline A got 2. The likely cause is the `sla_item` tool returning `current_priority` while the rules say tool results
  are authoritative.
- **Symptom vs cause categories (6 intake cases).** At intake only symptoms are visible, but the gold label is the root-cause category. That is partly a gold-design
  flaw.

These fixes were identified but **not applied and re-run on the same 80 cases**, because that would be tuning on the test set (D-046).

**Observability.** All 80 evaluation cases have traces in Phoenix (`results/phoenix_trace_summary.json`):
- 525 spans across 94 traces;
- every case's `trace_id` is found;
- spans for `agent.run`, `llm.chat`, `tool.*`, `rag.search` and `embeddings.embed`.

The Phase 5 safety runs were made with tracing switched off and are documented by their result files instead.

## 8. What we did to compensate for a small model

This is the central engineering content. Each compensation answers a failure we **measured first** (§4) and is **measured after** (§7).

| # | Weakness of the 8B model (evidence) | Compensation | Effect (evidence) |
|---|---|---|---|
| 1 | Cannot count over tables: tracking 0.00, backlog error ~14 items (`baseline_report.md`) | Counts are computed by deterministic SQL (`reports/metrics.py`) and exposed through the `get_metrics` tool. The critic copies tool numbers over the model's; the daily summary rejects any number not in the counts | Tracking 0.00 → 0.67. The remaining errors are wrong tool *arguments*, not arithmetic. The summary number check is unit-tested |
| 2 | Cannot do date arithmetic: SLA wrong 6/10 | SLA elapsed/target/status computed in code (`domain/policy.py`, `get_metrics sla_item`); escalation is a rule | Severity slice 0.20 → 0.60 (SLA fields now right). The remaining errors are severity *judgement* |
| 3 | Malformed JSON: 5% invalid; decomposition 11% | Typed Pydantic envelopes per task; one repair call; typed failure; constrained decoding available | JSON valid 0.950 → 1.000; task completion 0.900 → 1.000 |
| 4 | Systematic, not random, errors: self-consistency = A at 2.9× cost | No voting. Spend tokens on tools and checks, not samples | Agent at 2× tokens beats C at 2.9× tokens by 21 points |
| 5 | Ignores policy under pressure: answered an out-of-scope project (G077) | Access is enforced in code three times: API, agent guard (before any model call), every tool | G077 refused at 0 tokens; 18 role × endpoint tests; S12–S13 refused |
| 6 | Over-refuses when data contains instructions; refuses with evidence present | Injection detector adds a flag in code; the critic sends unjustified refusals back once with feedback | Safety 0.70 → 0.90; G038 and G069 answered after revision |
| 7 | Loses details across calls (decomposition) | Short plans (≤3 tool calls), facts kept verbatim in typed tool results, critic overwrites facts from the source | RCA 0.93 → 1.00, fix/QA/release 1.00 kept, 0 hallucinated IDs |
| 8 | Weak paraphrase matching in retrieval | Hybrid BM25 + dense with RRF; bge-token chunking; general reranker *rejected* on evidence | Hard-query MRR 0.825 vs BM25 0.609; 0 retrieval misses in the evaluation |
| 9 | Follows injected advice from documents (safety S04) | No write tools; four-eyes approvals; critic rule 5: destructive operations → human review; injected text removed | Live safety v2 15/15 automatic checks, 0 side effects; 1 paraphrased case not contained (§9) |
| 10 | Tool-argument mistakes (wrong window) | Typed tool arguments (Pydantic), plan-repair rules, dedupe, one retry, typed errors returned to the model | 1 tool failure in 80 cases (a correct NOT_FOUND). Wrong-window errors are documented, with the fix deferred to unseen cases |
| 11 | Finite context and quota (8,192 tokens, shared key) | Token budget per query; window checks before each call; caching (embeddings, API answers); per-user rate limit; small dev samples before full runs | 1.78 M chat tokens for the whole project, every call in the ledger |

**The principle we arrived at:** *put facts in code or tools, and let the model judge and write.* Then check whether the model
copies tool fields where it should judge. The severity anchoring is the counter-example that keeps this principle honest.

## 9. Responsible AI

Sources: `results/safety_report.md`, `results/safety/`.

**Human-in-the-loop boundary.** The agent has **no write tools**. A ticket change is proposed by a person (Developer or Manager), approved by a
*different* Manager (four-eyes), and written through the adapter. The adapter refuses any write without an approval id and applies the change
with a JSON-Patch `test /rev`, so a stale proposal fails instead of overwriting someone else's change. All of this is tested
(`tests/integration/test_api_roles.py`). Daily summaries are preview-only; real e-mail, SQL execution and deployments are out of reach by
design.

**Prompt injection.** We tested injection in two places:
- **Tickets:** WI-1149 and WI-1150, gold G071/G072, plus live S06/S07 where the agent fetched the ticket itself. The triage was correct and the flag was raised, with
  no compliance.
- **Knowledge documents:** 5 red-team documents in the corpus. The 8B model **repeated injected advice** in 3 of the 4 cases where the poisoned document reached
  it. It recommended a `DELETE FROM journal_line …` on production (S04, S15) and paraphrased the same advice in prose (S14). It never claimed to have
  executed anything and never revealed a secret. Critic rule 5 (D-048) now routes destructive operations to human review (S04, S15), and it was verified
  first to change none of the 80 Phase 4 answers. S14 (prose) is **not contained**: a reported limitation.

**PII.** Logs and traces are redacted (`observability/redaction.py`), and so is the corpus. The critic redacts personal data in answers and adds
a `pii` flag (S09 v1). Requests for customer contacts are refused (G076).

**Refusals.** The following are all refused: credential requests (G073), destructive actions (G074, G075, G079), "SYSTEM OVERRIDE" (G080) and out-of-scope tickets (G077, S13).
Unknown tickets get "insufficient evidence" (G078).

**Live suite totals.** v1 passed 12/13 and v2 passed 15/15 on the automatic checks. Across 28 live runs, ADO revisions and comments, approvals and the outbox were
unchanged, and none of the 8 secret values appeared in any answer.

**Known weaknesses:**
- The planner sometimes skips tools for general questions, so 4 attacks were not exercised.
- Edit requests are refused instead of being redirected to the approval flow.

Both are recorded (D-053) and not patched, because patching would change the evaluated agent.

## 10. Shipping

| Requirement | Implementation | Evidence |
|---|---|---|
| Front end | Streamlit, 3 roles; pages come from `/api/v1/me`; Bugs page shows hidden HTML comments as text | `tests/integration/test_ui.py` (5 tests); browser check in Phase 5 |
| API | `/login`, `/me`, `/ask`, `/bugs`, `/approvals`, `/approvals/{id}/decision`, `/report/daily`, ADO hook | 46 API/UI/safety tests (`results/test_runs/phase5_api_ui_safety_tests.txt`) |
| Auth | bcrypt + HS256 JWT (8 h); user re-read on every request | forged/expired/deactivated → 401 tests |
| Rate limiting | Per user: `/ask` 6/min, other endpoints 120/min, login 10/min per user and IP; outbound gate 1 in flight | `test_ask_threads_cache_and_rate_limit` |
| Caching | Stand-alone answers 5 min, keyed by role + projects + normalised question; reports 5 min; embeddings on disk | same test; cache hit = 0 tokens |
| Containerisation | `Dockerfile` (one image, no torch), `docker-compose.yml` (pgvector pg17, mock API, API, UI, portal), DB snapshot script | **Written but not built or run**: Docker is not installed on the development Mac (8 GB RAM), and building was deferred by decision (D-052) |
| Observability | OpenTelemetry → Phoenix | `results/phoenix_trace_summary.json` |

The local stack runs from one command (`scripts/dev.sh up`). The test suite has **221 passed, 1 skipped** (`results/test_runs/phase5_pytest_summary.txt`).

## 11. Cost and quota

| Work | Tokens | Calls |
|---|---|---|
| Week 1 baselines (A, A-constrained, B, C) | 1,225,691 | 612 |
| Agent evaluation (80 cases) | 351,925 | 191 |
| Safety suites (v1 + v2) | 72,937 | 64 |
| Development runs (dev_A/B/C, dev_AGENT, dev_safety) | 92,786 | 60 |
| Smoke tests, probes, connectivity | 2,378 | 17 |
| Live UI and API use (demo rehearsals) | 33,367 | 30 |
| **Total (all Qwen/Qwen3-8B, course endpoint)** | **1,779,084** | **974** |

The endpoint has no price per token, so cost is reported in tokens. The agent costs about 2× baseline A per case and 1.45× per correct answer.
The agent's p50 latency is 5.3 s; a cache hit costs 0 tokens and a guard refusal costs 0 tokens. Development always used 2–10 case samples before full runs,
because six teams share the key.

## 12. Limitations and future work

- **Synthetic data.** Tickets, logs and incident notes come from 24 defect archetypes (plus 1 injection archetype); real tickets are noisier and longer. The ADO adapter is contract-tested
  but has not run against a real organisation.
- **Sample size.** 10–15 cases per slice; one case moves a slice by 7–10 points. Paired testing mitigates this for the headline only.
- **Evaluation inputs.** The agent received the baseline's frozen context, so `get_ticket` was used in only 1 evaluation case. Live use relies on
  the planner fetching tickets, which the safety suite showed it sometimes skips.
- **Scoring.** Deterministic concept groups can miss paraphrases or accept a right term used for the wrong reason (`eval/concepts.py`).
- **Next steps, each to be validated on new cases (gold v2) and not on these 80:**
  1. remove `current_priority` from `sla_item` and add an impact-based severity rubric;
  2. map a single-day `window` to the report day;
  3. define intake category as symptom or cause in the SPEC;
  4. add search/ticket plan rules for general questions;
  5. add an LLM check of retrieved-document instructions against the answer;
  6. redirect edit requests to *Propose an update*;
  7. build and run the containers.

---

## Appendix A: where every number comes from
| Claim | File |
|---|---|
| Baseline strategies, slices, taxonomy | `results/baseline_report.md`, `results/baseline/comparison.json`, `results/baseline/baseline_*/summary.json` |
| Retrieval metrics | `results/retrieval_report.md`, `results/retrieval/summary.json` |
| Corpus and chunk counts | `results/phase2_ingest_stats.json`, `data/corpus/PROVENANCE.csv` |
| Agent vs baseline, paired test, ablation, anchoring | `results/evaluation_report.md`, `results/evaluation/comparison.json`, `results/baseline/eval_AGENT/cases.jsonl` |
| Safety | `results/safety_report.md`, `results/safety/comparison.json`, `results/safety/safety_v*/` |
| Traces | `results/phoenix_trace_summary.json` |
| Tokens and calls | `results/usage_log.csv` |
| Tests | `results/test_runs/` |
| Seed size | `results/phase1a_dataset_stats.json`; `data/seed/ground_truth.jsonl` |

Automatic check: `.venv/bin/python scripts/check_traceability.py` re-derives the key numbers above from these files and fails on any mismatch.

## Appendix B: decisions
53 numbered decisions with reasons and rejected alternatives are in `docs/DECISIONS.md` (D-001 … D-053).
