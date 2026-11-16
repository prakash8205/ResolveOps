# Phase 1a — Mock Azure DevOps portal and swappable integrations

## 1. What we built
We built a small, self-contained "Azure DevOps": a FastAPI service whose REST API has the same
URLs, field names, authentication and error shapes as real Azure Boards, plus a Streamlit board to
browse and edit bugs. A deterministic seed fills it with 150 realistic bugs and six weeks of history.
On the ResolveOps side we added an **adapter layer**: interfaces for work items, code, logs, mail and
identity, each chosen by `.env`. A sync engine copies work items and their full change history into
ResolveOps, triggered by service hooks with a polling fallback.

**Analogy:** a flight simulator. Pilots train on an exact replica of the cockpit, so on the real plane
the controls are where they expect them. Our "cockpit" is the ADO REST contract, and switching
planes is a `.env` change.

## 2. Why it is needed
- **The brief and PRD make ADO the system of record**, but we have no ADO access yet. Without a
  mock, every later phase (gold set, RAG, agents, PM report) would be blocked or would hard-code fake data.
- **Hard constraint:** reach every external system only through an adapter selected by config, so
  switching to real systems needs no code change (`SWITCH_TO_REAL_SYSTEMS.md`).
- **Honest evaluation:** the seed writes a hidden **ground truth** for each bug (true category, root cause,
  fix, duplicate-of). Gold answers in Week 1 come from it, not from any model.
- **PRD AC-01** (ingestion + deterministic status-history reconciliation) and **AC-07** (event-window
  counts) both need a trustworthy event history. Without one, the evening report would be guesswork.

## 3. How it works
```mermaid
flowchart LR
  subgraph MOCK["devops_mock (port 8100)"]
    API["FastAPI<br/>ADO REST 7.1 shapes<br/>PAT Basic auth"]
    DB1[("schema ado_mock<br/>work_items · updates<br/>comments · pats · hooks")]
    PORTAL["Streamlit portal<br/>(port 8502)"]
    SEED["seed.py<br/>150 bugs, 6 weeks"]
  end
  subgraph RO["ResolveOps (port 8000)"]
    HOOK["/api/v1/hooks/ado"]
    ADP["integrations/<br/>WorkItemSource = AdoRest client"]
    SYNC["sync.py"]
    DB2[("schema resolveops<br/>bugs · bug_events<br/>sync_state · webhook_inbox")]
  end
  PORTAL -- REST --> API
  SEED --> DB1
  API --> DB1
  API -- "service hook (workitem.updated)" --> HOOK
  HOOK --> SYNC
  POLL["poll --poll 300<br/>(fallback)"] --> SYNC
  SYNC --> ADP -- "REST (same calls as real ADO)" --> API
  SYNC --> DB2
```
1. Someone changes a bug (portal, API or, later, real ADO). The mock bumps `System.Rev`, stamps dates and
   stores a revision.
2. The mock POSTs a `workitem.updated` service-hook payload to ResolveOps, with Basic auth.
3. The receiver records the delivery in `webhook_inbox`, which is idempotent on the delivery id, and returns 202.
4. In the background, `sync_item` re-reads the item and its `/updates` through the adapter and upserts
   the snapshot. It inserts one immutable `bug_events` row per tracked field change, keyed `project:id:rev:field`.
5. If a hook is lost, polling (`ChangedDate >= cursor - 2 min`) catches up. The same keys make it safe to repeat.

## 4. Key files
**`devops_mock/store.py`**: the business rules of the mock.
| Line(s) | Meaning |
|---|---|
| `current = conn.execute("... for update", ...)` | Locks the row so two edits can't interleave (like `UPDLOCK`). |
| `if path == "/rev" and int(op.get("value")) != current["rev"]: raise AdoError(412, ...)` | JSON-Patch `test` on `/rev`: optimistic concurrency, like ETag/If-Match. |
| `if ... not _transition_ok(old_state, new_state): raise AdoError(400, "TF401320 ...")` | Enforces the Bug process (no jumping New → Closed). |
| `_apply_state_side_effects(...)` | Auto-stamps `ResolvedDate/By`, `ClosedDate/By`, `ActivatedDate`, `StateChangeDate`, as ADO does. |
| `delta[k] = {"oldValue": ..., "newValue": ...}` | Builds the revision exactly as `GET .../updates` returns it. |

**`devops_mock/app.py`**: routes such as `GET /{org}/{project}/_apis/wit/workitems/{id}`. Also:
- `caller()` decodes `Basic base64(":" + PAT)`, hashes the PAT with SHA-256 and looks it up. The plaintext is never stored.
- `work_item_updates()` reproduces ADO's `revisedDate = 9999-01-01` quirk for the latest revision.

**`devops_mock/wiql.py`**: turns WIQL into SQL. Field names and values are **bind parameters**, so a
crafted query can't inject SQL. `UNDER` uses `LIKE ... escape ''` because area paths contain
backslashes, which are LIKE's default escape character (a bug we caught while testing).

**`devops_mock/seed.py`**: draws from `seed_catalog.ARCHETYPES` with `random.Random(20261116)`, inside a fixed
window (5 Oct to 13 Nov 2026, 18:00 IST). The lifecycle simulation creates triage, escalation, blocking,
duplicates, QA failures, reopenings and closures through `store.apply_patch`, so the seeded history obeys the same rules as live edits.

**`resolveops/integrations/ado_rest.py`**: one client for mock *and* real ADO.
| Line(s) | Meaning |
|---|---|
| `token = base64.b64encode(f":{pat}".encode())` | ADO PAT auth: empty username, PAT as password. |
| `_scoped(...)`: `if item.project.lower() != project.lower(): raise ... NOT_FOUND` | ADO ids are organisation-wide, so we enforce project scope ourselves. |
| `params["timePrecision"] = "true"` | Without it, real WIQL compares dates by day only. |
| `delay = float(retry_after) if retry_after ... else self._delays[attempt]` | Honours ADO throttling's `Retry-After`. |
| `_check_write(approval_id)` | No write without `ADO_ALLOW_WRITES=true` **and** a human approval id. |
| `changed = parse_ts(fields["System.ChangedDate"]["newValue"]) or parse_ts(u["revisedDate"])` | Event time comes from ChangedDate, never the 9999 sentinel. |

**`resolveops/integrations/sync.py`**: `on conflict (event_id) do nothing` (idempotent events) and
`where resolveops.bugs.rev <= excluded.rev` (never overwrite newer data with older).

**`config/state_mapping.json`**: ADO state → canonical status plus categories. "Reopened" is a *transition*
from resolved/closed to open, not a state.

**`tests/contract/test_work_item_source_contract.py`**: 14 checks through the interface. By default they
run against an isolated mock; set `ADO_CONTRACT_TARGET=env` to use whatever `.env` points at.

## 5. New concepts
| Concept | Plain English | .NET / Azure comparison |
|---|---|---|
| Adapter / port | Interface that hides which external system is behind it | `IWorkItemRepository` + DI registration |
| `typing.Protocol` | An interface satisfied by shape; no inheritance needed | C# interface, but structural ("duck typing") |
| `@dataclass` | Class with auto constructor/equality for plain data | `record` |
| JSON-Patch | List of `add/replace/remove/test` operations on a JSON document | `JsonPatchDocument<T>` in ASP.NET Core |
| Optimistic concurrency | Reject a write if the version changed since you read it | ETag / `If-Match`, `rowversion` |
| WIQL | Azure Boards query language | — (you've used it in ADO queries) |
| Service hook / webhook | Server calls your URL when something changes | ADO Service Hooks, Event Grid push |
| Idempotency | Doing it twice has the same effect as once | Idempotency keys in APIM / Service Bus dedup |
| FastAPI `Depends` | Inject a function's result into a route (auth, DB connection) | ASP.NET DI + `[FromServices]`, auth handlers |
| `BackgroundTasks` | Run work after the response is sent | `IHostedService` queue / fire-and-forget |
| psycopg pool, `dict_row` | Postgres driver with pooled connections, rows as dicts | Npgsql with pooling + Dapper |
| Streamlit `st.navigation` | Multi-page app defined in Python | Razor Pages navigation |
| Contract test | Same test suite against any implementation of an API | Consumer-driven contract tests (Pact) |
| Deterministic seed | Fixed RNG seed so generated data is identical every run | `new Random(42)` in test data builders |

## 6. Design decisions and trade-offs
- **Mirror the real ADO REST contract instead of inventing a simpler API.** It costs a bit more work, but the
  production client is exercised every day. Rejected: an in-process fake (would not test HTTP, auth or JSON shapes).
- **Fields stored as JSONB keyed by real ADO names.** The API returns them verbatim, and any new field works
  without a migration. Rejected: one column per field.
- **Same DB server, separate schema (`ado_mock`).** RAM-friendly; the boundary is still enforced
  because ResolveOps never queries `ado_mock`, only the REST API. Rejected: a second Postgres instance.
- **Re-read on webhook instead of trusting the payload.** Payloads can be partial, out of order or replayed.
  Re-reading via the adapter makes hooks a "something changed" signal only.
- **Ground truth outside the API (`data/seed/ground_truth.jsonl`).** The copilot can never "see the answers".
- **Writes disabled by default, and need an approval id even when enabled.** Human-in-the-loop is enforced in
  the adapter, the last line of defence, not only in the UI.
- **SMTP, Azure Monitor and Entra as stubs with documented requirements.** Real sending is out of scope
  (the no-real-emails rule); interfaces and docs are ready.

## 7. Results so far
From `results/phase1a_dataset_stats.json` (no model used) and `results/test_runs/phase1a_pytest.txt`:
- **Dataset:** 150 bugs (Alpha 83, Beta 67), 983 revisions, 556 comments, 1,884 synced field-change events
  (25 of them reopen transitions). The window runs from 05-Oct-2026 12:28 to 13-Nov-2026 17:20 IST.
- **Ground-truth mix:**
  - Categories: performance 26, configuration 24, integration 20, crash 19, data_integrity 17, security 16, concurrency 15, ui 13.
  - Severities: 1→21, 2→75, 3→41, 4→13.
  - **39 bugs where the reporter's severity differs from policy.**
- **Lifecycle and quality cases:** 24 missing repro steps, 18 missing system info, 5 duplicates, 19 QA failures, 6 reopenings, 10 blocked.
- **Safety cases:** 8 bugs contain PII and 2 contain prompt injection.
- **Tests:** 66 passed (4 deselected live-endpoint tests). The contract suite against the live `.env`
  target passed 11 checks, with the 3 write checks skipped as designed.
- **What it means:** we have a reproducible system of record with known answers, a realistic share of
  messy tickets, and planted safety cases. This is the material the Week 1 gold set is built from.

## 8. How to explain this to others
**Talk track (2 min):** "We don't have Azure DevOps access yet, so we built a stand-in that speaks
exactly the same REST language: the same URLs, field names, PAT authentication, errors, even ADO's
odd quirks. ResolveOps talks to it through an adapter, the same class we'll point at dev.azure.com by
editing `.env`, and a contract test suite proves both behave the same. We seeded 150 realistic bugs
over six weeks, with QA failures, reopenings, duplicates, missing fields, PII and two hidden
prompt-injection tickets. Each bug carries a secret answer key that the copilot can never see, and we
use it to grade answers. Changes flow to ResolveOps via service hooks, with polling as a safety net,
and every change becomes an immutable event, so the PM's 'fixed today' count is computed, never guessed."

**Examiner questions**
1. *Isn't a mock "cheating"?* It's the system of record for a synthetic benchmark, clearly labelled. It
   mirrors the real API, so the production client is tested daily, and switching is a `.env` change verified by contract tests.
2. *How do you avoid double counting when a hook and a poll both deliver the same change?* Events have a
   deterministic primary key (`project:id:rev:field`) with `ON CONFLICT DO NOTHING`, and the snapshot only accepts equal or newer revisions.
3. *Why not trust the webhook payload?* Hooks can be partial, duplicated or out of order. We treat a hook as
   a signal and re-read through the authenticated adapter.
4. *How is project scoping enforced?* ADO ids are org-wide, so the adapter rejects any item whose
   `System.TeamProject` differs from the requested project. A contract test proves it.
5. *How do agents get prevented from changing tickets?* Writes are off by default (`ADO_ALLOW_WRITES=false`).
   Even when on, the adapter refuses any write without a human approval id, and the PAT for the MVP is read-only.

## 9. Try it yourself
```bash
cd ~/dev/resolveops && .venv/bin/uvicorn devops_mock.app:app --port 8100
```
(new terminal tab)
```bash
cd ~/dev/resolveops && .venv/bin/streamlit run devops_mock/portal/app.py --server.port 8502
```
```bash
cd ~/dev/resolveops && .venv/bin/python scripts/reset_demo_data.py && .venv/bin/pytest -m contract -v
```
Stop the servers with Ctrl-C when you're done (they use roughly 150–250 MB each).
