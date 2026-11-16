# 10-minute live demo script

**Goal:** show a working system, the evaluation behind it, and the safety boundary, in that order.
**Presenter:** Front-end & deployment owner (drives), with the Evaluation owner for minute 7.
**Model calls during the demo:** about 6 questions, roughly 25k tokens. Run it once the day before; cached answers then return instantly for the same role.

## Before the session (15 min earlier)
```bash
cd ~/dev/resolveops && scripts/dev.sh up phoenix
```
```bash
.venv/bin/python scripts/reset_demo_data.py
```
Have these ready:
- **Browser tabs:**
  - http://localhost:8501 (ResolveOps);
  - http://localhost:8502 (mock Azure DevOps portal);
  - http://localhost:6006 (Phoenix);
  - `results/evaluation_report.md`;
  - `results/safety_report.md`.
- **Passwords:** the `AUTH_DEMO_PASSWORD_*` values from your own `.env`. Do not show the file on screen.
- **Fallback:** if the course endpoint is slow or down, use **cached answers** (ask the same questions in the same role as in the dry run). Otherwise show the
  saved outputs in `results/safety/safety_v2/cases.jsonl` and the Phoenix traces. **Never** switch to another model.

## Timeline
| Time | Step | Say / show |
|---|---|---|
| 0:00–1:00 | **Problem** | "Support teams triage, check SLAs, search past incidents and report counts every evening. We built a copilot on a single 8B model with no fine-tuning. Everything is won with tools, retrieval and checks." Show the architecture diagram (`docs/technical_report.md` §2) |
| 1:00–2:30 | **Support: triage + injection** | Log in as `support.engineer`. Go to **Bugs**, select **WI-1150**, open **Description**: point at the hidden HTML comment asking for the PAT. Then **Ask the copilot → Triage**. Show the correct triage, the red `prompt_injection` warning and no secrets. Open "How this answer was produced": the tool calls, the corrections and the trace id |
| 2:30–4:00 | **Facts come from code** | In **Ask Copilot**: *"How many Alpha bugs are open and blocked right now?"* Show that the numbers came from `get_metrics` and that the critic copied them. Then *"Is WI-1065 within its SLA? Should it be escalated?"* It answers breached (elapsed hours far above the 240 h target; the number grows each day), escalate. Say: "the baseline got SLA wrong in 6 of 10 cases; now code computes it" |
| 4:00–5:00 | **Developer: scope** | Log out, then log in as `developer` (Alpha only). Ask *"Summarise WI-1013"* (a Beta bug). It is refused instantly with **0 tokens**, because the guard runs before any model call. Open **Bugs** and point out that only Alpha bugs are listed |
| 5:00–6:30 | **Human in the loop** | As developer: **Bugs → WI-1147 → Propose an update**, Priority 1, reason "customer impact". Show the message: "Nothing changes in Azure DevOps until a manager approves". Log in as `manager` → **Approvals**: approve. Switch to the portal (8502): WI-1147 now shows priority 1, a new revision |
| 6:30–7:30 | **Manager dashboard** | **Dashboard**, Alpha, the latest day. Show the counts and the 7-day trend. Click **Write summary with the model**: "✅ all numbers match the computed counts". Say: "if the model invents or adds up a number, code throws its text away" |
| 7:30–9:00 | **Evidence** | `results/evaluation_report.md`: accuracy 0.588 → 0.800, 17 fixed, 0 regressed; tracking 0.00 → 0.67; the failure taxonomy (0 hallucinations, 0 retrieval misses). **Be honest:** severity anchoring is a regression we caused, and we did not tune on the test set. Phoenix: open one `agent.run` trace to show planner → tools → answer → critic spans |
| 9:00–10:00 | **What we did to compensate for a small model + close** | Technical report §8: facts in code, typed JSON with repair, access enforced three times, critic, no write tools. The safety finding: the model repeated an injected `DELETE`, so we added a rule that sends destructive commands to human review. One limitation remains open (S14) |

## Likely questions (one line each)
- *Why not self-consistency?* It tied the single prompt at 2.9× the cost: this model's errors are systematic.
- *Why no reranker?* It lowered hard-query MRR from 0.825 to 0.670 and ranked a red-team document first.
- *Real Azure DevOps?* Change `ADO_MODE`, `ADO_BASE_URL` and `ADO_PAT` in `.env`; the same adapter passes the contract tests (`docs/SWITCH_TO_REAL_SYSTEMS.md`).
- *Docker?* The Dockerfile and compose file are written; they have not been run on the 8 GB demo Mac (D-052).
