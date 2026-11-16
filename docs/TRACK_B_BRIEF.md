# Track B Capstone Brief — "API-Side"

Source: Capstone Project Templates, Executive Post Graduate Programme in Generative AI and Agentic AI (IIT Kharagpur). Only the parts relevant to Track B are reproduced here. **These requirements override any project design choice.**

## Programme parameters

| Parameter | Specification |
|---|---|
| Team size | 6 members |
| Duration | 4 weeks |
| Assumed effort | ~8–10 focused hours per person per week (working professionals) |
| Curriculum coverage | Modules 1–5: transformers, prompting, RAG, PEFT, multimodal, agents, serving, responsible AI |
| Track | Track B — API only, ≤8B backend |

Both tracks are designed so that the intellectual difficulty sits in the design and evaluation decisions rather than in infrastructure setup. Starter repositories, notebooks and containers are supplied beforehand; the learning is in what teams choose to do with them.

## Title

**Multi-Agent Operations Copilot: An Agentic System Built Entirely on a Hosted ≤8B Inference API**

## Scenario

The team is given only an OpenAI-compatible chat-completions endpoint backed by a single shared ≤8B instruct model, plus an embeddings endpoint. They cannot change weights, inspect logits, or swap in a frontier model. Everything must be won through prompting, retrieval, tool design, orchestration and evaluation. This is deliberately the harder engineering discipline — and closer to what most participants will actually do at work.

Suggested domains: procurement and vendor-review assistant, travel-and-expense policy agent, competitive-research analyst, incident postmortem drafter, financial-report question-answering agent, HR policy navigator.

## What the team must build

### I. Task decomposition (Week 1)
A written specification of what the copilot does, what it must refuse, and what a correct answer looks like. Plus an evaluation set of **60–100 realistic queries with gold answers, written before any code**.

### II. Prompt engineering baseline (Week 1)
Single-agent, single-prompt attempt. Systematic comparison of **at least three prompting strategies** (structured output with few-shot, chain-of-thought or self-consistency, decomposition prompting). Small models break in specific ways — the team must document how theirs breaks.

### III. RAG over a real corpus (Week 2)
**500–2,000 documents.** Required: chunking experiments, hybrid retrieval (BM25 plus dense), a reranker, and citation-grounded answers. **Retrieval recall@k must be measured separately from end-to-end answer quality** — a key diagnostic when the generator is weak.

### IV. Agentic layer (Week 3)
A multi-agent or tool-using system (LangGraph, CrewAI, AutoGen, or hand-rolled) with **at least three tools**, an explicit **planner → executor → critic** loop, **persistent state across turns**, and error handling for tool failures, malformed JSON, infinite loops and token budget caps.

### V. Evaluation and observability (Week 3–4)
End-to-end accuracy against the Week 1 evaluation set, task completion rate, average tool calls per task, cost and latency per query, and a **failure taxonomy** separating retrieval miss, reasoning error, tool-call error and hallucination. Tracing via LangSmith, Langfuse or OpenTelemetry.

### VI. Ship it (Week 4)
Streamlit or React front-end, containerised, with rate limiting and caching. Responsible-AI section covering prompt-injection tests against the document corpus, PII handling, refusal behaviour, and a stated human-in-the-loop boundary for consequential actions.

> Small models fumble tool calls, so constrained decoding, JSON schema validation and retry logic are the core engineering content of this track.

## Role split for six members

| Role | Responsibility |
|---|---|
| Domain spec & eval design | Scope definition, gold-answer evaluation set, refusal policy |
| Prompt engineering | Strategy comparison, structured output, failure characterisation |
| RAG / retrieval | Chunking, hybrid search, reranking, citation grounding |
| Agent orchestration & tools | Planner/executor/critic loop, tool interfaces, state and memory |
| Observability & safety | Tracing, failure taxonomy, prompt-injection and PII testing |
| Front-end & deployment | UI, containerisation, rate limiting, caching, demo |

## Deliverables

- Git repository with the full agent stack
- Trace dashboard showing real query executions
- Evaluation report including the failure taxonomy
- 12-page technical report
- 10-minute live demo

## Guardrails that keep it doable in four weeks

- The endpoint, an API key with a per-team token quota, and a starter agent skeleton will be provided.
- Corpus capped at **2,000 documents**; agent capped at **10 steps per query**.
- **Week 1 gate:** evaluation set frozen and baseline numbers recorded **before any agent code is written**. This is the single most common failure mode — teams that build first and evaluate later have nothing to report.
- The weakness of the 8B model is an explicit learning objective, not a complaint. **"What did we do to compensate for a small model?" is a graded section.**

## Track B emphasis

| | Track B (API) |
|---|---|
| Modules emphasised | 2, 4, 5 |
| Core skill | Orchestration and evaluation |
| Hardest week | Week 3 (agent reliability) |

## Grading

| Component | Weight |
|---|---|
| Technical depth and rigour | 30% |
| Punctuality and consistent progress | 25% |
| Working deployed system | 20% |
| Report and demo | 25% |

## Provided infrastructure (as received so far)

- **Embeddings endpoint:** `https://103.42.50.41:1035/v1/embeddings`, model `bge-small-en-v1.5` (384-dim), max 16 texts per request, max 512 model tokens per text, self-signed CA certificate `vm02-ca.crt`. See `other_docs/course_material/VM02_Embeddings_Access/Embedding_API_Quickstart.md`.
- **Chat-completions endpoint:** `https://103.42.50.41:1034/v1/chat/completions` (groups 046-065, VM04), model `Qwen/Qwen3-8B`, CA certificate `vm04-ca.crt`. Limits: 1 active request per group key, 60 requests/min, 8,192 tokens input+output, output 512 default / 1,024 max. Supports streaming and tool calls; no embeddings. See `other_docs/course_material/Track_B_Inference_API_Learner_Guide.docx.txt`.
- **Starter agent skeleton:** _pending from coordinator_.
