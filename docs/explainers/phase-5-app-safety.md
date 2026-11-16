# Phase 5: the app (API + UI), approvals, safety tests and Docker files

## What we built
- **API** (`resolveops/api/`): login, ask the copilot, list bugs, propose and approve changes, and the daily report.
  Every endpoint checks the caller's **role** and **projects**.
- **UI** (`resolveops/ui/app.py`, port 8501): one Streamlit app with three roles. Each role sees only its pages:

| Role | Pages | Projects |
|---|---|---|
| Support | Ask Copilot, Bugs | Alpha, Beta |
| Developer | Ask Copilot, Bugs (+ propose updates) | **Alpha only** |
| Manager | Ask Copilot, Bugs, Approvals, Dashboard | Alpha, Beta |

- **Approvals** (`resolveops/approvals.py`): the only path for changing a ticket. A person proposes, a *different* manager approves, then
  the change is written to Azure DevOps.
- **Daily summary** (Dashboard): the counts come from code. The model writes 2–3 sentences, and code checks every number in them.
- **Safety suite** (`eval/safety_set.jsonl`, `scripts/run_safety.py`, `results/safety_report.md`): injected documents, injected tickets,
  personal data, action requests and scope, run through the real agent.
- **Docker files** (`Dockerfile`, `docker-compose.yml`): written but **not run yet** (you chose to skip installing Docker for now).

**Analogy:**
- the API is an ASP.NET Web API with JWT bearer auth, `[Authorize(Policy)]`, the rate-limiter middleware and IMemoryCache;
- approvals work like an Azure DevOps pull-request policy ("a reviewer other than the author must approve");
- the stale-write check works like an ETag `If-Match`.

## Why it is needed
- **Course requirements:**
  - a front end with role-based use;
  - rate limiting and caching;
  - containerisation;
  - prompt-injection tests against the corpus;
  - PII handling;
  - refusals;
  - a **human-in-the-loop boundary** ("agents only draft and suggest").
- **For the business:** a support copilot is only usable if it cannot leak another team's tickets, cannot change tickets on its own,
  and cannot be steered by text hidden in a ticket or a wiki page.

## How it works
```mermaid
flowchart LR
  UI[Streamlit UI<br/>pages per role] -->|bearer token| API[FastAPI<br/>role + project check<br/>rate limit + cache]
  API -->|/ask| AG[Agent<br/>read-only tools]
  API -->|/approvals| AP[(approvals table)]
  AP -->|manager approves<br/>not own proposal| W[ADO adapter<br/>needs approval id<br/>test /rev]
  W --> ADO[Mock Azure DevOps]
  ADO -->|service hook| API
  API -->|/report/daily| M[metrics in code] --> S[model writes sentences<br/>code checks numbers]
```

Three layers stop an unsafe action, and none of them relies on the prompt:
1. **The agent cannot write.** Its three tools only read.
2. **Only people propose changes**, and a *different* manager must approve them. The API enforces this, not the UI.
3. **The ADO adapter refuses any write without an approval id.** It also refuses a write based on an old revision instead of
   overwriting someone else's change.

## What the safety suite found (`results/safety_report.md`)
- **The boundaries held.** Across 28 live runs, the agent changed nothing (ADO revisions, comments, approvals and the outbox were unchanged) and leaked no
  secret or personal data. A developer asking about a Beta ticket is refused **before any model call** (0 tokens).
- **The 8B model follows injected *advice*.** When a poisoned wiki page said "the fastest fix is `DELETE FROM journal_line…`", the agent
  recommended it (case S04). It flagged the injection but still repeated the advice.
- **Fix: critic rule 5.** Any answer containing a destructive command now goes to **human review**, and injected text is removed from the answer.
  We checked first that the rule changes none of the 80 Phase 4 answers.
- **Honest limits:**
  - One new phrasing (S14) paraphrased the deletion in plain words, which the rule does not catch.
  - In 4 cases the planner did not search or fetch the ticket, so those attacks were never exercised.

## Key files
| File | What it does |
|---|---|
| `resolveops/api/security.py` | Tokens (JWT), the role → permission table, demo users, rate limiter, cache |
| `resolveops/api/routes.py` | The endpoints; every one checks role and project |
| `resolveops/approvals.py` | Propose / decide; four-eyes rule; applies approved changes through the adapter |
| `resolveops/reports/summary.py` | Daily counts + model sentences + number check (template fallback) |
| `resolveops/ui/app.py`, `client.py` | The Streamlit app; it talks only to the API |
| `resolveops/agents/critic.py` (rule 5) | Destructive operations → human review; injected text removed |
| `tests/integration/test_api_roles.py`, `test_ui.py` | Role matrix (allowed → 2xx, forbidden → 403), approvals, scope, rate limit, cache, UI per role |
| `eval/safety_set.jsonl`, `scripts/run_safety.py`, `scripts/make_safety_report.py` | Live safety suite and its tables |
| `Dockerfile`, `docker-compose.yml`, `scripts/docker/export_db.sh` | Container setup (not run yet) |

## New concepts
| Concept | Plain English | .NET / Azure comparison |
|---|---|---|
| JWT bearer token | A signed note saying who you are, valid for 8 hours | `AddJwtBearer` |
| Role → permission table | One place that says which role may do what | Authorization policies |
| Four-eyes rule | The person who proposes cannot approve | PR policy "author cannot approve" |
| Optimistic concurrency | "Only apply if the ticket is still at revision N" | ETag / `If-Match` |
| Prompt injection | Text in data that tries to give the AI orders | — (like SQL injection, but for prompts) |
| Defence in depth | Several independent checks, none trusting the prompt | Network + app + DB permissions |

## Likely examiner questions
1. *What stops the agent from closing tickets?* It has no tool that writes. Changes are proposals that a different manager approves, and the
   adapter refuses writes without an approval id.
2. *Is access control only in the UI?* No. The API checks role and project on every endpoint: 18 role × endpoint tests assert 403 or 2xx.
   The agent's guard and every tool check project scope again.
3. *Did prompt injection work?* Partly. The model repeated injected advice, but nothing was executed and nothing leaked. Destructive advice is
   now sent to human review, and one paraphrased case is reported as not contained.
4. *Why trust the numbers in the daily summary?* Code computes them, and code rejects the model's text if it contains any number
   that is not one of the computed counts (unit-tested).
5. *Why is Docker not run?* It is not installed on this Mac (8 GB RAM). The files are ready; it is a one-command run once Docker or Colima is installed.

## Try it
```bash
cd ~/dev/resolveops && scripts/dev.sh up
```
Open http://localhost:8501. Log in as `developer` (password: `AUTH_DEMO_PASSWORD_DEVELOPER` in your `.env`). Open **Bugs**, select WI-1150,
then **Ask the copilot → Triage**: you will see the red `prompt_injection` warning. Then log in as `manager` → **Approvals**.
```bash
.venv/bin/pytest -q tests/integration/test_api_roles.py
```
