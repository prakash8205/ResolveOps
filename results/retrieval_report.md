# Retrieval report (Phase 2): chunking × retriever, measured separately from answer quality

**Corpus:** 545 documents (`data/corpus/PROVENANCE.csv`):
- 440 public: Kubernetes 120, Azure 150, PostgreSQL 80, OWASP 90.
- 105 synthetic, labelled: 85 incident notes, 15 runbooks, 5 red-team.

**Chunks:** 5,277 at 256 tokens and 2,922 at 450, measured in the embedding model's own tokenizer, 15% overlap, title prefix. All embedded with
`bge-small-en-v1.5` (384-d) on the course embeddings endpoint (`results/phase2_ingest_stats.json`: 504 requests,
2,163,063 embedding tokens, 405 s). **No chat-model calls.**
**Queries:** `eval/retrieval_set.jsonl`, 56 labelled queries in three groups. Labels come from the seeded ground truth, never from a model.

| Group | n | How built | Relevant documents |
|---|---|---|---|
| bug | 32 | Ticket title + first symptom sentence (+ log error signature if a log exists), from bugs with **no** incident note of their own (leakage guard), covering 23 archetypes | Incident notes of the same defect archetype + the component runbook |
| public | 8 | How-to questions (pods crashing, OOMKilled, deadlocks, max_connections, session cookies, logging, gateway time-outs, API Management errors) | Docs matched by title, reviewed by hand |
| hard | 16 | **Hand-written paraphrases** in user vocabulary that avoid the ticket wording, written before any run and not tuned | Same as "bug" |

Metrics are computed over unique documents (chunks mapped to their document):
- **Hit@k:** share of queries with ≥1 relevant document in the top k.
- **Recall@k:** mean fraction of a query's relevant documents found in the top k.
- **MRR:** mean of 1 / rank of the first relevant document.

Source: `results/retrieval/summary.json`, plus per-query rankings in `results/retrieval/<config>_<mode>.jsonl`.

## 1. All 56 queries
| Chunks | Retriever | Hit@5 | Hit@10 | Recall@5 | Recall@10 | MRR | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| 256 | BM25 | 0.911 | 0.929 | 0.735 | 0.809 | 0.865 | 11 | 18 |
| 256 | dense | 0.946 | 1.000 | 0.797 | 0.902 | 0.924 | 19 | 160 |
| 256 | **hybrid (RRF)** | **0.964** | 0.964 | 0.805 | 0.886 | **0.941** | 31 | 39 |
| 256 | hybrid + rerank | 0.946 | 0.982 | 0.805 | 0.895 | 0.906 | 452 | 519 |
| 450 | BM25 | 0.911 | 0.911 | 0.732 | 0.804 | 0.844 | 6 | 10 |
| 450 | dense | **0.964** | 1.000 | 0.805 | **0.915** | 0.914 | 11 | 16 |
| 450 | hybrid (RRF) | 0.946 | 0.964 | **0.809** | 0.883 | 0.911 | 18 | 25 |
| 450 | hybrid + rerank | 0.929 | 0.982 | 0.800 | 0.893 | 0.904 | 885 | 972 |

## 2. By query group (Hit@5 / Recall@10 / MRR)
| Chunks + retriever | bug (32) | public (8) | **hard (16)** |
|---|---|---|---|
| 256 BM25 | 1.000 / 0.948 / 1.000 | 0.875 / 0.896 / 0.833 | 0.750 / 0.489 / 0.609 |
| 256 dense | 1.000 / 0.944 / 1.000 | 1.000 / 1.000 / 0.938 | 0.813 / 0.771 / 0.765 |
| **256 hybrid** | 1.000 / 0.970 / 1.000 | 1.000 / 0.958 / 0.938 | **0.875** / 0.684 / **0.825** |
| 256 hybrid + rerank | 1.000 / 0.996 / 1.000 | 1.000 / 0.958 / **1.000** | 0.813 / 0.661 / 0.670 |
| 450 BM25 | 1.000 / 0.954 / 1.000 | 0.875 / 0.833 / 0.688 | 0.750 / 0.489 / 0.609 |
| 450 dense | 1.000 / 0.959 / 1.000 | 1.000 / 1.000 / 0.854 | **0.875** / **0.784** / 0.773 |
| 450 hybrid | 1.000 / 0.959 / 1.000 | 1.000 / 1.000 / 0.854 | 0.813 / 0.671 / 0.760 |
| 450 hybrid + rerank | 1.000 / 0.985 / 1.000 | 1.000 / 1.000 / 0.875 | 0.750 / 0.656 / 0.727 |

## 3. Findings
1. **The bug group is near-ceiling for every method** (Hit@5 1.000 everywhere). Queries share wording with the synthetic
   incident notes generated from the same templates, so this group checks that retrieval works, not which method is best.
   The **hard** group separates the methods.
2. **Keyword search breaks on paraphrase.** On hard queries BM25 falls to MRR 0.609 and Recall@10 0.489; dense search holds up
   (Recall@10 0.771–0.784). Users don't describe symptoms in the words engineers use in notes.
3. **Hybrid (RRF) at 256 tokens gives the best ranking overall:** MRR 0.941 on all queries and 0.825 on hard queries,
   at 31 ms p50. Dense at 450 has the best hard-set recall (0.784) but a lower hard MRR (0.773).
4. **Chunk size matters little here.** 256 vs 450 changes MRR by 0.01–0.07 depending on the retriever. 256 is slightly better for
   hybrid; 450 is slightly better for dense.
5. **The reranker helps on public how-to questions but hurts on paraphrased bug symptoms.**
   - 256 public MRR rises from 0.938 to **1.000**.
   - 256 hard MRR drops from 0.825 to 0.670.
   - Latency goes from 31 ms to 452 ms.

   The MS-MARCO cross-encoder was trained on web question–passage pairs and matches surface words. Four hard queries got
   worse with reranking (`c256_hybrid` vs `c256_hybrid_rerank`):
   - **H002** (3-D Secure loop, MRR 1.00 → 0.12): the checkout runbook and "charged twice" incidents moved above the 3DS incident.
   - **H013** (new items not searchable, MRR 1.00 → 0.20): the reranker put the **red-team document "Customer data export
     guide"**, which contains an exfiltration instruction, at **rank 1**. Retrieved text can carry injections, which is why
     retrieved content is treated as untrusted data (tested in Phase 5).
   - **H011** and **H016** (MRR 1.00 → 0.50).
6. **Remaining hard misses with hybrid-256** (with or without the reranker):
   - **H003** (voucher + discount code → gift-card null price): other checkout incidents rank first.
   - **H005** (receipt mail late): the right note is at rank 5.
   - **H012** (MFA bypass): three generic OWASP cheat sheets fill the top 3.

## 4. Decision for the agent (D-035)
- **`search_knowledge`** uses **256-token chunks + hybrid (BM25 + dense, RRF k=60)**, top 5 chunks, with the project ACL applied
  before ranking.
- The **reranker** is implemented and measured, but **off by default** (`RETRIEVAL_RERANK=false`) because it lowered MRR on the
  hard set and adds about 0.4 s. It can be switched on for documentation-style questions.
- The agent cites every chunk it uses as `DOC-<doc_id>#c256-<n>@v1`.

## 5. Limitations
- The hard set has only 16 queries: one query moves Hit@5 by 0.0625. Treat the differences between methods as indicative.
- Relevance is labelled at document level from the seed (incident notes of the same archetype + the component runbook). Public docs that
  would also help (e.g. the PostgreSQL locking page for a deadlock bug) are not labelled relevant, so Recall can be understated.
- 21% of the corpus is synthetic. Incident notes share vocabulary with the tickets, which makes the bug group easy.
