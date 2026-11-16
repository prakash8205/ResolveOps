# Phase 3 — The agent (Planner → Executor → Critic)

## What we built
A LangGraph agent that answers a production-support request in six steps:
1. **Guard:** checks access in code.
2. **Planner:** an LLM call produces a typed plan.
3. **Tools:** the plan's tool calls run.
4. **Answer:** an LLM call drafts the reply.
5. **Critic:** code checks plus an LLM grounding check.
6. **Finalize:** produces the result.

There are three tools: `get_ticket`, `search_knowledge` and `get_metrics`. State is saved in PostgreSQL, so a follow-up question in
the same conversation sees the earlier one.

**Analogy:** a junior engineer (the model) with a checklist, three internal tools and a senior reviewer
(the critic). The junior writes the analysis. Anything that is a fact or a number comes from the tools, and the reviewer
fixes or sends back anything ungrounded.

## Why it is needed
- **Course requirements:**
  - Week 3: ≥3 tools, an explicit planner → executor → critic loop, persistent state, and error handling for tool failures, malformed JSON, loops and token caps.
  - A ≤10-step cap.
  - Trace dashboard.
- **Week 1 baseline:** the baseline showed exactly where the 8B model fails (`results/baseline_report.md`):
  - counting 0.00;
  - SLA arithmetic wrong in 6 of 10 cases;
  - a scope violation;
  - injection over-refusal.

  The agent is designed around those failures.

## How it works
```mermaid
flowchart LR
  Q[request + caller] --> G{Guard<br/>code}
  G -- out of scope --> F[Finalize]
  G --> P[Planner<br/>LLM, typed JSON<br/>+ plan rules]
  P --> T[Tools<br/>scope-checked]
  T --> A[Answer<br/>LLM]
  A --> C{Critic<br/>code checks + LLM grounding}
  C -- REVISE once --> A
  C -- PASS / REFUSE / HUMAN_REVIEW --> F
  F --> S[(Postgres checkpoint<br/>history per thread)]
```
| Weakness seen in Week 1 | What the agent does instead |
|---|---|
| Miscounts (backlog off by ~14) | `get_metrics` computes counts; the critic **copies tool numbers over** the model's |
| SLA arithmetic | `get_metrics kind=sla_item` returns elapsed/target/status; escalate = rule in code |
| Answered an out-of-scope bug (G077) | **Guard** checks every `WI-…` in the request against the caller's projects **before any LLM call**; every tool checks scope again |
| Refused a whole task because of injected text (G071) | Injection detector adds the flag; the critic sends refusals caused only by injected text back for revision |
| "Insufficient evidence" with evidence present (G038, G069) | The critic sends it back once, with the reason |
| Invented work-item IDs | The critic sends it back for revision |
| Facts readable from the ticket (area path, missing fields) | Taken from the ticket text in code |
| Personal data in answers | Redacted in code |

## Key files
| File | What it does |
|---|---|
| `resolveops/agents/tools.py` | The 3 tools; `Caller` (user, role, projects); scope checks inside each tool; failures returned as typed results |
| `resolveops/agents/schemas.py` | `Plan` (task, work items, ≤3 tool calls) and `CriticVerdict` |
| `resolveops/agents/prompts.py` | Planner and critic prompts; agent rules added to the Week 1 answer prompt |
| `resolveops/agents/critic.py` | The deterministic critic: every rule maps to an observed baseline failure; every change is recorded |
| `resolveops/agents/graph.py` | LangGraph state, nodes, routing, step cap, token budget, Postgres checkpointer |
| `resolveops/evaluation/strategies.py` (`strategy_agent`) | Runs the agent on gold cases with the **same inputs as the baseline** plus tools |
| `tests/unit/test_agent.py` | 10 failure-path tests with a scripted fake model (0 tokens) |
| `tests/integration/test_agent_tools.py` | Real tools on the test DB: scope, metrics parity, "as of" tickets, persistence across turns |

## Error handling (all tested)
- **Tool failure:** retried once if the failure is transient, then reported to the model ("say what is missing"). The tool never crashes the graph.
- **Malformed JSON:** one repair call. The planner then falls back to a rule-based plan; the answer becomes a `MALFORMED_MODEL_OUTPUT` failure (or keeps the previous valid draft).
- **Loops:** at most 3 tool calls, identical calls deduplicated, at most 1 critic revision, ≤10 graph steps (`STEP_BUDGET_EXCEEDED`).
- **Token budget:** `AGENT_QUERY_TOKEN_BUDGET` (12,000) across all calls in a query; when exhausted, the agent keeps the best draft or returns `TOKEN_BUDGET_EXCEEDED`.

## Results so far (dev run only: 10 gold cases, `results/baseline/dev_AGENT/`)
- **8 of 10 correct.** On these same 10 cases, baseline A got 4 right (G026, G041, G046, G051); the agent keeps all four.
  - **Now correct:** G016 (SLA), G056 (counts), G038 (no over-refusal) and G077 (scope refused in code, 0 tokens).
  - **Still wrong:** two category labels (G001, G071). These are model judgement on labels that are genuinely close in our taxonomy.
- **Cost:** about 4.2k tokens per case (baseline A: 2.2k); p50 7.2 s (nearest-rank, from `summary.json`).
- **Not the evaluation:** the full 80-case evaluation and failure taxonomy are Phase 4 (`results/evaluation_report.md`).

## Likely examiner questions
1. *Isn't copying tool numbers over the model's answer cheating?* No, it's the design. Counts and SLA are deterministic business rules; the PRD says
   metrics must not be "derived by LLM guessing". The model writes the narrative; the code owns the numbers. Every
   correction is logged and reported.
2. *Where exactly is the planner → executor → critic loop?* `graph.py`: `planner` → `tools` + `answer` (the executor) → `critic`,
   with a conditional edge back to `answer` for one REVISE.
3. *How is access control enforced?* Twice, in code: the guard checks the request before any LLM call, and each tool checks again.
   The prompt is not trusted for security.
4. *What persists across turns?* LangGraph's Postgres checkpointer stores the state per `thread_id`. The planner and the answer step
   see the last 3 exchanges.
5. *What happens if the model keeps producing bad JSON?* One repair, then a typed failure. The graph never loops on it.

## Try it
```bash
cd ~/dev/resolveops && scripts/dev.sh up
```
```bash
.venv/bin/python -c "from resolveops.agents.graph import Agent; from resolveops.agents.tools import Caller; r=Agent().run('How many Alpha bugs are open and blocked right now?', Caller('pm','project_manager',['Alpha','Beta']), task='metrics'); print(r.verdict, r.envelope['result'], r.corrections)"
```
This makes 2 real model calls. Open http://localhost:6006 to see the trace (start Phoenix with `scripts/dev.sh up phoenix`).
