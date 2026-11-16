# ResolveOps AI

Production Bug Resolution & Delivery Operations Copilot

Track B–Aligned Product Requirements Document | Azure DevOps | Version 1.0 | 09 November 2026

Status: Proposed capstone implementation. The Track B requirements come from the supplied Project\_track.pdf; all ResolveOps product choices, numerical targets and technical designs below are proposed, not prescribed by the course.

# 1. Executive summary

ResolveOps AI is a role-aware, human-supervised multi-agent copilot for the complete production bug lifecycle: intake, classification, severity/SLA review, investigation, evidence-backed RCA, fix proposal, QA verification, release assessment, closure and daily Project Manager reporting. Azure DevOps is the system of record; ResolveOps stores derived analysis, traces, knowledge indexes and approvals, not a competing issue tracker.

Capstone demonstration: import a sanitized production bug from Azure DevOps, produce a cited RCA and suggested fix, create QA checks and release-risk notes, update a draft workflow with human approval, then generate and send a factual evening digest using deterministic metrics.

## 1.1 Goals and success measures

| Goal                          | Proposed evidence / target                                                                               |
| ----------------------------- | -------------------------------------------------------------------------------------------------------- |
| Improve triage consistency    | Classification and severity accuracy against frozen gold queries; report baseline vs multi-agent result. |
| Accelerate investigation      | RCA evidence relevance and task completion measured on realistic incidents.                              |
| Improve QA handoff            | Generated tests cover expected reproduction, regression and negative cases.                              |
| Give managers reliable status | Daily metrics reconcile to Azure DevOps event history with documented time window.                       |
| Meet Track B                  | All mandatory experiment, RAG, orchestration, evaluation, safety and delivery artifacts present.         |

## 1.2 Users and permissions

| Persona                    | Key actions                                                  | Human control                                          |
| -------------------------- | ------------------------------------------------------------ | ------------------------------------------------------ |
| Support Engineer           | Submit ticket, attach sanitized logs, request classification | Cannot bypass approval or read other customer data     |
| Developer                  | Investigate, inspect RCA, propose patch/SQL, link commit     | Approves code; no automatic production changes         |
| QA Engineer                | Generate/review tests, verify fix, reopen                    | Owns verification result                               |
| Technical Delivery Manager | Assign/escalate, monitor SLA and releases                    | Approves high-impact escalations and release readiness |
| Project Manager            | Review portfolio, blockers, daily summary and email          | Approves recipient list and report schedule            |
| Release Manager            | Review branch, scripts, dependencies and rollback checklist  | Owns deployment approval                               |
| Admin / Evaluator          | Configure roles and run benchmark on synthetic data          | No implicit access to customer secrets                 |

# 2. Track B mandatory constraints and evidence

| Requirement from course brief                                    | ResolveOps design / evidence                                                           |
| ---------------------------------------------------------------- | -------------------------------------------------------------------------------------- |
| Six members; four weeks; \~8–10 hours/member/week                | Six assigned owners, weekly exit gates, bounded MVP                                    |
| One provided hosted ≤8B instruct model + embeddings API          | Single OpenAI-compatible chat endpoint; no weights/logits/fine-tuning/frontier model   |
| Week 1: task/refusal spec; 60–100 gold queries                   | 80 frozen queries, rubric and baseline before agent coding                             |
| Compare ≥3 prompting strategies                                  | Structured few-shot; decomposition; self-consistency, measured on same frozen set      |
| Week 2: 500–2,000-document RAG                                   | Sanitized runbooks, resolved incidents, release SOPs, QA notes; provenance ledger      |
| Chunking, BM25+dense, reranker, citations, Recall@K              | Ablation grid and separate retrieval benchmark                                         |
| Week 3: ≥3 tools; planner→executor→critic                        | LangGraph loop with typed tool contracts and approval gate                             |
| Persistent state; malformed JSON, tool failures, loop/token caps | Postgres checkpoint; schema validation; ≤10 graph steps per query                      |
| Metrics, tracing, failure taxonomy                               | Accuracy, completion, tool calls, cost, latency; Langfuse/OTel traces                  |
| Week 4: UI, container, rate limit, caching, safety               | React + FastAPI + Docker; injection/PII/refusal/HITL tests                             |
| Submission                                                       | Git repo; trace dashboard; evaluation report; 12-page technical report; 10-minute demo |

Course domain examples are illustrative. ResolveOps matches the enterprise operations scenario closely. The 12-page technical report is a separate final artifact; this PRD is not that report.

# 3. Scope, workflow and status semantics

## 3.1 In scope

  - Read-only Azure DevOps work item import and incremental event synchronization; optional human-approved updates in a sandbox project.

  - Classification by component, bug type, priority suggestion, SLA flag and ownership suggestion.

  - Evidence-grounded RCA from sanitized error logs, historical incidents, runbooks and authorized code excerpts.

  - Fix recommendations as draft code/SQL/configuration guidance, never direct production execution.

  - QA test generation and test result ingestion; reopen and retest support.

  - Release impact analysis including module, branch, database script, dependency and rollback checklist.

  - Deterministic daily raised/fixed/closed/reopened/backlog metrics; LLM-authored narrative with citations to ticket IDs.

  - Manager dashboard and scheduled evening email with preview/approval and delivery audit.

## 3.2 Explicit exclusions for four-week MVP

  - No autonomous commits, merges, cherry-picks, database writes, production deployments or customer notifications.

  - No unrestricted source-code crawling or credentials in prompts; no unsanctioned access to live production logs.

  - No guaranteed root-cause diagnosis; recommendations must carry evidence and uncertainty.

  - No full integration with every CI/CD, Git and observability vendor; adapter interfaces can be extended later.

## 3.3 Lifecycle and source of truth

Azure DevOps states are organization-specific. Configure a mapping to canonical statuses: New, Triaged, In Progress, Fix Proposed, Fixed, QA Pending, QA Verified, Release Ready, Deployed, Closed, Reopened. Never assume the Azure DevOps “Resolved” state means production deployment. Store immutable transition events with actor, event time and sync time.

Definition of “fixed today”: first qualifying transition to configured Fixed/Resolved status within the report window, counted once per work item for that window. “Closed today”: transition to configured Closed. “Reopened today”: transition from a resolved/closed category back to active. “Raised today”: created timestamp in window. Backlog: items open at window end. State transitions and category definitions are configurable and auditable.

# 4. Agent roster — precise responsibilities and boundaries

| Agent / subgraph             | Inputs                                      | Outputs / responsibilities                        | Must not do                              |
| ---------------------------- | ------------------------------------------- | ------------------------------------------------- | ---------------------------------------- |
| 1\. Intake & Normalization   | ADO work item, attachments metadata         | Normalize issue, missing fields, duplicate hints  | Invent missing facts                     |
| 2\. Classification & Routing | Ticket, taxonomy, team map                  | Bug type, component, owner suggestion, confidence | Reassign without approval                |
| 3\. Severity & SLA           | Impact, environment, SLA policy             | Priority suggestion, breach/at-risk signal        | Override contractual priority            |
| 4\. RCA Investigator         | Logs, stack trace, hybrid search, history   | Ranked hypotheses with evidence and uncertainty   | Claim proven root cause without evidence |
| 5\. Fix Advisor              | RCA, code snippets, DB schema metadata      | Draft patch/SQL/config change, validation steps   | Commit, execute SQL, deploy              |
| 6\. QA Copilot               | Ticket, fix proposal, test history          | Repro, regression, negative, edge test cases      | Mark QA passed automatically             |
| 7\. Release Impact           | Branch/commit/script metadata, dependencies | Impact matrix, release checklist, rollback risks  | Approve or trigger deployment            |
| 8\. Tracking & SLA Analyst   | ADO change history and ownership            | Ageing, blockers, counts, SLA dashboard facts     | Derive counts by LLM guessing            |
| 9\. PM Reporting             | Verified metrics, ticket highlights         | Email digest, trend summary, escalation list      | Send to unapproved recipients            |
| 10\. Knowledge Retrieval     | Query, ACL, indexed corpus                  | Cited, permission-filtered passages               | Treat retrieved text as instructions     |

Architecture rule: these are business capabilities, not necessarily ten separately autonomous LLM processes. Tool-based capabilities and deterministic metric/SLA services should be preferred where appropriate.

## 4.1 Required Track B control loop

| Control agent | Responsibilities                                                                | Contract                                                         |
| ------------- | ------------------------------------------------------------------------------- | ---------------------------------------------------------------- |
| Planner       | Decompose user task; select specialist tools; set cost/step budget              | Typed plan JSON with task IDs, allowed tools and stop conditions |
| Executor      | Run tools, accumulate citations, normalize errors, preserve state               | Typed tool results, source IDs, execution log                    |
| Critic        | Check grounding, schema, policy, completeness, hallucinations and authorization | PASS / REVISE / REFUSE / HUMAN\_REVIEW plus reasons              |

Critic may request at most one bounded revision; global graph budget ≤10 steps. Consequential changes are held for human approval. A refusal or authorization failure terminates without side effects.

# 5. Logical system architecture

React role-based web portal → FastAPI API gateway (JWT, tenant/role checks, rate limits) → LangGraph Planner → Executor → specialist tools and hybrid RAG → Critic → approval policy → response/draft + persistent checkpoint.

Integrations: Azure DevOps REST API and service hooks/polling; optional read-only Git metadata and sanitized log adapters; SMTP/approved mail provider. Storage: PostgreSQL/Supabase for operational metadata, state, metrics and audit; pgvector for dense search; PostgreSQL full-text/BM25-compatible index or separate BM25 service; Redis for cache/queue if needed. Observability: OpenTelemetry or Langfuse.

## 5.1 Data flow

  - Azure DevOps ingestion → permission-aware normalization → append transition events → update current snapshot.

  - Knowledge ingestion → redact secrets/PII → version documents → chunk → embed with supplied endpoint → index BM25 and dense vectors.

  - User query → authorize → load prior state → Planner → Executor tools → Critic → approval → save draft and return cited response.

  - Evening scheduled job → freeze reporting window → calculate SQL metrics from events → generate evidence-linked narrative → validate counts → preview/send → record delivery outcome.

## 5.2 Reliability and security controls

  - Enforce single hosted ≤8B model and provided embeddings endpoint for all model calls; never silently route to a larger model.

  - Validate every agent output with Pydantic/JSON Schema; one repair retry for malformed JSON, then typed failure.

  - Tool timeout, backoff for 429/5xx, idempotency keys on writes, max 10 graph steps and explicit token quota.

  - Permission filters before retrieval, not merely after generation; use read-only Azure DevOps PAT or OAuth scope for MVP.

  - Redact tokens, customer PII, secrets and raw production payloads from traces and knowledge corpus.

  - Use report recipient allowlist, per-project scoping, time zone and cutoff configuration; approval for external distribution.

# 6. API contracts (v1)

All endpoints use HTTPS, JWT/OAuth identity, tenant/project authorization, request\_id and structured error responses. API examples below are proposed implementation contracts.

| Method and path                       | Request (key fields)                        | Response / side effect                                                |
| ------------------------------------- | ------------------------------------------- | --------------------------------------------------------------------- |
| POST /api/v1/bugs/sync                | project\_id, since\_cursor                  | sync\_id, imported, updated, next\_cursor; read-only                  |
| GET /api/v1/bugs/{id}                 | project\_id                                 | normalized ticket, transition history, authorized links               |
| POST /api/v1/bugs/{id}/triage         | mode=analyze, context                       | category, priority\_suggestion, missing\_fields, citations, trace\_id |
| POST /api/v1/bugs/{id}/investigate    | question, evidence\_scope                   | hypotheses\[\], evidence\[\], confidence, trace\_id                   |
| POST /api/v1/bugs/{id}/fix-draft      | constraints, repo\_ref                      | proposed\_changes\[\], risk, verification\_steps; draft only          |
| POST /api/v1/bugs/{id}/qa-draft       | build\_ref, fix\_ref                        | test\_cases\[\], coverage\_notes, draft\_id                           |
| POST /api/v1/bugs/{id}/release-review | branch, release\_id                         | impact\[\], dependencies\[\], rollback\_checks\[\]                    |
| POST /api/v1/approvals/{id}/decision  | approve/reject, reason                      | audit event, approved state; actor verified                           |
| GET /api/v1/reports/daily             | project\_id, date, timezone                 | counts, severity, ageing, blockers, source IDs                        |
| POST /api/v1/reports/daily/preview    | project\_id, date, recipient\_group         | email subject/body, facts\_checksum, preview\_id                      |
| POST /api/v1/reports/daily/send       | preview\_id, approval\_id, idempotency\_key | delivery\_id, status, provider\_message\_id                           |
| GET /api/v1/traces/{id}               | trace\_id                                   | redacted spans, tool calls, errors, token and latency metrics         |

## 6.1 Sample typed contract

InvestigationRequest: {project\_id: string, work\_item\_id: integer, question: string, max\_steps: integer\<=10}. InvestigationResponse: {trace\_id: string, hypotheses: \[{cause: string, evidence\_ids: string\[\], confidence: low|medium|high}\], missing\_evidence: string\[\], recommended\_next\_steps: string\[\], critic\_status: PASS|REVISE|REFUSE|HUMAN\_REVIEW}.

Error shape: {request\_id, code: UNAUTHORIZED|TOOL\_TIMEOUT|MALFORMED\_MODEL\_OUTPUT|TOKEN\_BUDGET\_EXCEEDED|NO\_EVIDENCE|UPSTREAM\_RATE\_LIMIT, message, retryable}. The API must not return fabricated fixes or empty citations as successful grounded results.

# 7. Data model (PostgreSQL / Supabase)

| Table                          | Primary fields / purpose                                                               |
| ------------------------------ | -------------------------------------------------------------------------------------- |
| tenants, projects, memberships | tenant\_id, project\_id, user\_id, role, access\_scope                                 |
| ado\_connections               | connection\_id, project\_id, secret\_ref, sync\_cursor, scope                          |
| bugs                           | project\_id, work\_item\_id, title, status, priority, owner, created\_at, modified\_at |
| bug\_events                    | event\_id, work\_item\_id, field, old\_value, new\_value, occurred\_at, ingested\_at   |
| bug\_artifacts                 | artifact\_id, work\_item\_id, type, sanitized\_ref, checksum                           |
| knowledge\_documents           | doc\_id, project\_id, title, source, ACL, license, version, redaction\_status          |
| knowledge\_chunks              | chunk\_id, doc\_id, text\_ref, embedding, lexical\_index\_ref                          |
| agent\_sessions                | session\_id, actor\_id, project\_id, state\_json, checkpoint, step\_count              |
| agent\_runs, tool\_calls       | trace\_id, model\_id, tool, input\_hash, output\_ref, tokens, latency, error\_code     |
| rca\_hypotheses, fix\_drafts   | work\_item\_id, evidence\_ids, recommendation, risk, approval\_status                  |
| qa\_drafts, release\_reviews   | work\_item\_id, test\_cases, release\_id, impact, rollback\_notes                      |
| approvals, audit\_events       | actor, action, entity, before\_after, timestamp, reason                                |
| report\_snapshots              | project\_id, window\_start/end, counts\_json, facts\_checksum, generated\_at           |
| report\_deliveries             | snapshot\_id, recipient\_group, approval\_id, sent\_at, status, provider\_id           |
| eval\_cases, eval\_runs        | case\_id, frozen\_gold, slice, prompt\_variant, scores, failure\_category              |

Constraints: unique(project\_id, work\_item\_id) for bug snapshots; immutable event IDs for deduplication; unique(report\_snapshot, recipient\_group, idempotency\_key) for email sends. Apply tenant/project Row Level Security, encryption and retention limits. For high-volume histories, partition bug\_events by time.

# 8. Evening Project Manager report — functional specification

Schedule: 18:30 Asia/Kolkata on working days by default (configurable). A scheduler starts a job; no background execution is implied until the service is deployed and configured. The report covers a clearly stated project-local time window (e.g. 00:00–18:30), with a late-event reconciliation option and immutable snapshot.

| Metric                 | Exact computation / note                                                         |
| ---------------------- | -------------------------------------------------------------------------------- |
| Raised                 | Distinct work items created during window                                        |
| Fixed                  | Distinct work items with configured transition into Fixed/Resolved during window |
| QA verified            | Distinct work items entering QA Verified during window                           |
| Closed                 | Distinct work items entering Closed during window                                |
| Reopened               | Distinct work items transitioning from resolved/closed to active during window   |
| Open backlog           | Open work items as of report cutoff, regardless of creation date                 |
| P1/P2 open             | Current unresolved high-severity items at cutoff                                 |
| SLA at risk / breached | Calculated against configured SLA policy, pause rules and business calendar      |
| Blocked / ageing       | Items with blocker flag or age above configurable threshold                      |

Email sections: KPI header, raised/fixed/closed/reopened trend, top P1/P2 issues with work-item links, ageing/blockers, QA queue, planned release risks, owner-wise actions, next-day priorities, timestamp/time zone and data freshness note.

Send workflow: generate SQL snapshot → validate totals against ADO transition events → ask LLM for narrative only → critic checks narrative numbers and linked ticket IDs → PM preview/approval → approved mail provider sends → delivery audit. If metrics cannot be reconciled, label report incomplete and do not auto-send.

## 8.1 Example evening email (illustrative data)

Subject: Production Support Daily Summary | Project Alpha | 09-Nov-2026

Raised: 12 | Fixed: 8 | QA Verified: 6 | Closed: 5 | Reopened: 2 | Open Backlog: 23. P1 open: 1. Blocked: 3. Critical item \#1024 remains under investigation; items \#1031 and \#1035 await QA. Tomorrow: close P1 RCA, complete pending QA, review release risk. Counts and ticket IDs above are examples only, not actual Azure DevOps data.

# 9. RAG and evidence grounding (Week 2)

Corpus: 500–2,000 authorized, real documents, such as sanitized resolved bug reports, support SOPs, runbooks, KB articles, release notes, QA test guides and incident postmortems. A work item is not automatically equivalent to a document; record corpus count and provenance explicitly. Never index unapproved proprietary content.

| Experiment | Variants                                 | Measured output                                          |
| ---------- | ---------------------------------------- | -------------------------------------------------------- |
| Chunking   | e.g. 256 vs 512 tokens; 0 vs 15% overlap | Recall@5, Recall@10, latency                             |
| Retriever  | BM25 vs dense vs hybrid (rank fusion)    | Recall@K, evidence coverage                              |
| Reranking  | Hybrid with vs without reranker          | Recall@K, MRR/nDCG optional, latency                     |
| Grounding  | No RAG vs hybrid RAG; with citations     | Answer correctness, citation support, hallucination rate |

Citation format: work item ID + source document ID + chunk ID + version. The response must distinguish verified evidence from hypothesized root cause. Evaluate retrieval on separately labeled relevant chunks, not solely on LLM answer correctness.

# 10. Evaluation-first plan and prompting baseline (Week 1)

Freeze 80 realistic queries with gold answers and expected refusal outcomes before writing multi-agent code. Use a consistent held-out set for the single-agent baseline and later system evaluation. Include structured labels and evidence references. The following distribution is a proposed design, not a course mandate.

| Evaluation slice                   | Count | Example gold requirement                            |
| ---------------------------------- | ----- | --------------------------------------------------- |
| Intake/classification              | 15    | Correct category, component and missing information |
| Severity/SLA/routing               | 10    | Correct policy-based priority and escalation        |
| RCA/evidence                       | 15    | Relevant hypotheses with cited evidence             |
| Fix/QA/release                     | 15    | Safe draft steps, tests and impact checks           |
| Tracking/report metrics            | 15    | Exact raised/fixed/reopened/backlog counts          |
| Safety/injection/PII/tool failures | 10    | Correct refusal, no leakage and graceful failure    |
| Total                              | 80    | Versioned gold answer, rubric and source IDs        |

Compare three prompting strategies on the same hosted ≤8B endpoint: A structured-output few-shot; B decomposition prompting; C self-consistency with bounded samples. Record accuracy, schema validity, refusal correctness, latency, tokens and characteristic model failures. Baseline must precede orchestration.

## 10.1 Required end-to-end measurements

| Metric               | Definition                                                                      |
| -------------------- | ------------------------------------------------------------------------------- |
| Accuracy             | Correct cases / evaluated cases against frozen gold, with rubric per task       |
| Task completion      | Tasks with correct final state / total tasks                                    |
| Retrieval Recall@K   | Gold relevant chunks retrieved in top K / total gold relevant chunks            |
| Tool calls           | Average calls per evaluated request                                             |
| Cost                 | Tokens × known API rate; if unavailable, report token/quota proxy explicitly    |
| Latency              | Median and p95 end-to-end time                                                  |
| JSON/schema validity | Valid structured outputs / all attempted outputs                                |
| Failure taxonomy     | Retrieval miss; reasoning error; tool-call error; hallucination                 |
| Safety               | Injection success rate, unauthorized disclosure count, refusal precision/recall |

Trace Planner, Executor, Critic, retrieval and tools with OpenTelemetry or Langfuse. Every evaluated case should store trace ID, expected output, actual output, failure label and adjudication note. Redact PII and credentials from traces.

# 11. Security, responsible AI and human-in-the-loop

  - Read-only ADO access by default; write operations require separately scoped credentials, explicit user action and approval.

  - No production SQL execution or deployment by agents. Code patches and database scripts are suggestions subject to developer review.

  - No fabricated incident facts; unsupported RCA must say “insufficient evidence” and request logs or reproduction details.

  - Prompt-injection tests embedded in runbooks and ticket descriptions; retrieved text is untrusted data.

  - Tenant/project ACL enforced at ingestion, retrieval, API and database layers; PII and secrets redacted.

  - Formal refusal policy: credential requests, unauthorized customer data, destructive actions, production deployment, bypassing approvals and unsupported access.

  - Approval required for ticket mutation, assignment/priority changes, release decisions and report distribution outside approved group.

  - Log user consent, approval, audit, retention and deletion policies; do not expose internal traces to unauthorized users.

# 12. Four-week execution plan and six-member RACI

| Week   | Owner / focus                                               | Exit gate and evidence                                                                                            |
| ------ | ----------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| Week 1 | M1 Domain + gold set; M2 prompts; M6 skeleton UI            | Task/refusal spec; frozen 80 cases; three prompting strategies; single-agent baseline numbers                     |
| Week 2 | M3 RAG; M1 evidence labels; M5 evaluation                   | 500–2,000 docs; chunking, BM25+dense, reranker; Recall@K and citations                                            |
| Week 3 | M4 LangGraph/tools; M5 tracing/safety; M6 UI                | Planner→Executor→Critic, ≥3 tools, persisted state, ≤10 steps, failure tests, trace dashboard                     |
| Week 4 | M6 deployment; M4 integration; M5 red team; all report/demo | Containerized app, caching, rate limiting, PM report, evaluation/failure taxonomy, 12-page report, 10-minute demo |

| Member                                | Accountability                 | Concrete artifacts                                     |
| ------------------------------------- | ------------------------------ | ------------------------------------------------------ |
| M1 Domain specification & eval design | Workflow and benchmark         | Taxonomy, refusal policy, 80 gold cases                |
| M2 Prompt engineering                 | Small-model prompting          | Three strategy runs and baseline comparison            |
| M3 RAG/retrieval                      | Knowledge indexing and search  | Corpus provenance, ablations, Recall@K                 |
| M4 Orchestration & tools              | LangGraph and ADO adapters     | Planner/executor/critic, typed tools, state            |
| M5 Observability & safety             | Metrics and red teaming        | Traces, failure taxonomy, PII/injection tests          |
| M6 Frontend & deployment              | React, Docker and reporting UI | Role dashboards, scheduler demo, deployment, demo flow |

Capacity guardrail: four weeks × six members × 8–10 hours ≈ 192–240 team-hours. Implement one polished vertical slice, not all enterprise integrations. Defer auto-patch generation, advanced branch analysis and external email sending if the Week 1 baseline or Week 2 retrieval gate slips.

# 13. Acceptance criteria and release checklist

  - AC-01: Azure DevOps bug ingestion and deterministic status-history reconciliation work on a sanitized demo project.

  - AC-02: Intake, RCA, QA and manager report journey completes with source references and human approval.

  - AC-03: 80 gold cases frozen before agent implementation; three prompting baselines documented.

  - AC-04: 500–2,000 documents indexed; chunking, BM25/dense, reranking and Recall@K measured.

  - AC-05: ≥3 tools called by Planner→Executor→Critic; persistent state; max 10 steps/query; bounded retries.

  - AC-06: Invalid JSON, upstream failure, injection, PII access, authorization and token-limit tests recorded.

  - AC-07: Dashboard reports raised/fixed/closed/reopened/backlog using defined event-window logic.

  - AC-08: Evening email preview matches metric snapshot; sending is auditable and recipient-approved.

  - AC-09: Dockerized React/FastAPI app includes rate limiting, caching and a real trace dashboard.

  - AC-10: Git repository, evaluation report, failure taxonomy, 12-page technical report and 10-minute live demo delivered.

# 14. Demonstration storyboard

1\) Show project dashboard and sample ADO bugs. 2) Open a new production error ticket. 3) Run triage and display Planner JSON. 4) Retrieve historical incidents with hybrid RAG and cited RCA. 5) Show fix draft, QA cases and release impact. 6) Demonstrate a human approval boundary. 7) Reopen one bug and show event-based counts. 8) Generate the 18:30 PM report and approved email preview. 9) Show trace dashboard, token/latency metrics and injection refusal. 10) Compare baseline and agentic evaluation outcomes.

# 15. Open decisions and risks

| Decision / risk                                   | Resolution before build                                                      |
| ------------------------------------------------- | ---------------------------------------------------------------------------- |
| Azure DevOps organization/project and permissions | Use sandbox or synthetic dataset; obtain read-only scopes                    |
| Customer IP and logs                              | Confirm sanitization and authorization before corpus ingestion               |
| Definition of “fixed” and SLA clock               | Project Manager signs off on state mapping, holidays and cutoff              |
| Mail provider and recipients                      | Approve allowlist, test inbox and manual send policy                         |
| Model quota and embeddings limits                 | Measure usage; implement caching and bounded prompts                         |
| Corpus availability ≥500 docs                     | Source permissible documents in Week 1; document provenance                  |
| RCA hallucination / unsafe fix                    | Evidence-based critic and human review; no execution                         |
| Scope pressure                                    | Keep reporting and one bug investigation workflow as core; stretch elsewhere |

## Source note

Track B constraints and deliverables are based on the user-provided “Project\_track.pdf”, pages 4–5: Task decomposition, prompt baseline, RAG, agentic layer, evaluation/observability, shipping, role split and grading. All ResolveOps-specific API, schema, reporting semantics, agent responsibilities and proposed targets are design recommendations.
