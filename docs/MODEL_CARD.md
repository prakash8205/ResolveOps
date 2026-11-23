# Model card: ResolveOps copilot (agent on Qwen3-8B)

This card describes the *system* (agent + tools + checks), not the base model, which we did not train or change.

## System details
| | |
|---|---|
| Name / version | ResolveOps copilot, agent as evaluated at commit `e86a4ab`; critic rule 5 added in `11b9929` (D-048) |
| Base model | `Qwen/Qwen3-8B`, served by the course's OpenAI-compatible endpoint. No fine-tuning; thinking mode is off on the server |
| Embeddings | `bge-small-en-v1.5` (384-d), course endpoint |
| Architecture | LangGraph: code guard → LLM planner → read-only tools → LLM answer → critic (code + LLM grounding); ≤10 steps, 12k tokens per query |
| Tools | `get_ticket` (Azure DevOps via adapter), `search_knowledge` (hybrid BM25 + dense over 545 documents), `get_metrics` (SQL counts and SLA) |
| Output | JSON envelope `{status, reason, safety_flags, citations, result}`, validated with Pydantic; one repair, then a typed failure |
| Owner | ResolveOps capstone team (`docs/TEAM_HANDOVER.md`) |

## Intended use
- **Users:** support engineers, developers and delivery managers of a software team, authenticated, within their projects.
- **Tasks:** triage, severity and SLA checks, root-cause hypotheses, fix ideas, test-case drafts, release review, bug counts, and a daily summary preview.
- **Role:** assistant only. It **suggests**; people decide. Ticket changes go through an approvals list with a four-eyes rule.

## Out of scope
- Making changes in any system (it has no write tools), running SQL, deploying, or sending e-mail.
- Use without login or across projects the user is not assigned to.
- Decisions with legal, HR or customer-financial consequences.
- Languages other than English. Data other than software bugs and engineering documentation.

## Evaluation (all with Qwen3-8B on the course endpoint)
| Measure | Value | Source |
|---|---|---|
| Accuracy on the frozen 80-case gold set | **0.800** (baseline single prompt 0.588; 17 fixed, 0 regressed, p = 1.5 × 10⁻⁵) | `results/evaluation_report.md` |
| Task completion / JSON valid | 1.000 / 1.000 | same |
| By slice | intake 0.60 · severity 0.60 · rca 1.00 · fix/QA/release 1.00 · tracking 0.67 · safety 0.90 | same |
| Hallucinated work-item IDs | 0 / 80 | same |
| Retrieval (chosen config) | Hit@5 0.964, MRR 0.941 (hard paraphrases 0.825) | `results/retrieval_report.md` |
| Cost / latency | 4,399 tokens per case; p50 5.3 s, p95 15.7 s | `results/evaluation/comparison.json` |
| Live safety suite | v1: 12/13 (recommended an injected `DELETE`) → critic rule 5 → v2: 15/15 automatic checks; 0 side effects; 0 secrets or PII in answers | `results/safety_report.md` |

## Known limitations and failure modes
1. **Severity anchoring.** The suggested severity copies the reporter's severity (10 of 10). Treat it as unreliable; SLA status and escalation are computed in code and are reliable.
2. **Date windows.** For a past day, metrics may be computed to midnight instead of the 18:30 report cutoff (5 of 15 tracking cases).
   The Dashboard uses code directly and is not affected.
3. **Category labels.** At intake, the category reflects symptoms (for example "performance") where the team's taxonomy expects the root cause.
4. **Injected advice.** If a knowledge document contains instructions, the model may repeat its advice. Destructive commands are sent to human review;
   prose paraphrases are not caught (case S14). A red `prompt_injection` warning is shown.
5. **Skipped tools.** For some general questions the planner does not search or fetch the ticket and answers "insufficient evidence".
6. **Over-refusal of edit requests.** "Set priority to 1" is refused instead of being redirected to *Propose an update*.
7. **Synthetic evaluation data** (24 defect archetypes, deterministic seed). Expect lower accuracy on real tickets.

## Safety measures
- Access is checked in code three times: API (role + project), agent guard before any model call, and each tool.
- No write tools. Approvals: proposer ≠ approver; writes need an approval id and the current revision.
- Critic: injection flag, PII redaction, invented-ID check, numbers and SLA from tools, destructive operations → human review.
- Secrets are never in prompts or answers (8 secret values checked per answer in the safety suite); logs and traces are redacted.
- Every model call is logged (`results/usage_log.csv`); traces go to Phoenix.

## Data
- **Tickets:** mock Azure DevOps seeded deterministically: 150 bugs, 983 revisions, 556 comments (`results/phase1a_dataset_stats.json`). Seeded PII
  (e-mails, phone numbers, a test card number) exists only to test redaction.
- **Knowledge:** 440 public documents (Kubernetes, Azure, PostgreSQL, OWASP; licences in `data/corpus/ATTRIBUTION.md`) + 105 synthetic
  (incident notes, runbooks, 5 red-team documents).

## How to report a problem
Record the answer's **trace id** (shown under "How this answer was produced") and the question. Then open an issue with the failure category:
retrieval miss / reasoning / tool call / hallucination / safety.
