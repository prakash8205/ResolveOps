# 00: The big picture (read this first)

## In one paragraph
ResolveOps is a copilot for a production-support team. You log in as Support, Developer or Manager and ask in plain English: "triage
WI-1147", "why is WI-1094 failing?", "how many Alpha bugs are blocked?". An agent built on the course's small model (Qwen3-8B) plans the
work, looks things up with three tools, checks its own answer and replies with sources. It never changes anything by itself: a proposed
ticket change waits until a different manager approves it.

**Analogy:** a junior engineer (the model) with a checklist, three internal tools, a senior reviewer (the critic) and a change-approval
board (the approvals list).

## The whole system on one page
```mermaid
flowchart LR
  U["You<br/>(browser, :8501)"] --> UI[Streamlit UI] --> API["ResolveOps API (:8000)<br/>login · role + project check"]
  API --> AG["Agent<br/>guard → planner → tools → answer → critic"]
  AG --> T1[get_ticket] --> ADO["Mock Azure DevOps (:8100)<br/>portal :8502"]
  AG --> T2[search_knowledge] --> KB["Knowledge base<br/>545 documents"]
  AG --> T3[get_metrics] --> SQL["Counts + SLA in code"]
  AG --> M["Qwen3-8B<br/>(course endpoint)"]
  API --> AP["Approvals"] --> ADO
  AG -.-> PX["Phoenix traces (:6006)"]
```

## How we built it: the phases and what each proved
| Phase | What | The one thing to remember | Explainer |
|---|---|---|---|
| S, 0 | Machine setup; model and embedding clients | One model endpoint, 1 request at a time, retries, every call logged | `phase-S-…`, `phase-0-…` |
| 1a | Mock Azure DevOps + adapters | Same code for mock and real ADO; switch in `.env` | `phase-1a-…` |
| 1 | Spec, 80-case gold set, 3 prompt strategies | Frozen **before** agent code. The 8B model can't count (0.00) or do SLA dates (6/10 wrong) | `phase-1-week1-gate.md` |
| 2 | Knowledge base + retrieval experiment | Hybrid search with 256-token chunks wins; the general reranker hurt | `phase-2-rag.md` |
| 3 | The agent | Facts and numbers come from tools and code; the model judges and writes | `phase-3-agent.md` |
| 4 | Evaluation | 0.588 → **0.800**, 17 fixed, 0 broken; honest regression on severity | `phase-4-evaluation.md` |
| 5 | API, UI, approvals, safety | Access in code; no write tools; four-eyes; the injected-`DELETE` finding and its fix | `phase-5-app-safety.md` |
| 6 | Write-ups | Technical report, model card, demo script, team handover, traceability check | this file |

## Five ideas that explain every design choice
1. **Measure before building.** The gold set and baseline came first, so every later change has a number attached.
2. **Small models fail systematically.** Voting (self-consistency) didn't help; the same mistake repeats. So we removed the tasks it fails
   (counting, dates) from the model and gave them to code.
3. **Put facts in tools, judgement in the model.** Then check that the model doesn't copy a tool field where it should judge: our severity regression.
4. **Never trust the prompt for security.** Access, approvals and the "no writes" rule are enforced in code, in more than one place.
5. **Report honestly.** We didn't fix failures on the test set and re-run it. Weaknesses are listed with their evidence.

## Where to find things
| I want to… | Go to |
|---|---|
| Run it | `README.md` → `scripts/dev.sh up` → http://localhost:8501 |
| See every number | `results/` (reports + raw files); `docs/technical_report.md` Appendix A |
| Know why something was decided | `docs/DECISIONS.md` |
| Know what's done | `docs/PLAN.md` |
| Know my role's part | `docs/TEAM_HANDOVER.md` |
| Present it | `docs/demo_script.md` |
| Understand a term | `docs/GLOSSARY.md` |
