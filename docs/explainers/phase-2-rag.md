# Phase 2 — Knowledge base and retrieval (RAG)

## What we built
A searchable knowledge base of **545 documents**:
- **Public docs (440):** Kubernetes, Azure, PostgreSQL and OWASP, with licences recorded.
- **Synthetic, labelled (105):** past-incident notes, runbooks and red-team documents.

The documents are cut into chunks, turned into vectors and stored in Postgres (pgvector). On top sit four ways to search
(keyword, vector, hybrid, hybrid + reranker), and we measured which one finds the right documents, **separately from answer quality**.

**Analogy:** building the team wiki plus its search box, then checking the search box returns the right page before
anyone relies on it.

## Why it is needed
- **Course requirement:** 500–2,000 documents, chunking experiments, BM25 + dense hybrid, a reranker, citations, and Recall@k measured on its own.
- **For the agent:** when it investigates a bug, it needs past incidents and runbooks. If search returns the wrong
  page, even a perfect model gives a wrong answer, so we measure search on its own.

## How it works
```mermaid
flowchart LR
  S[Sources<br/>k8s · Azure · Postgres · OWASP<br/>+ synthetic] --> L[loaders.py] --> R[redact + cap 4k tokens]
  R --> P[PROVENANCE.csv]
  R --> C[chunk 256 / 450<br/>bge tokens, 15% overlap] --> E[embed bge-small<br/>cached] --> V[(pgvector)]
  C --> B[BM25 index]
  Q[query + caller projects] --> ACL[ACL filter first] --> B & V --> F[RRF fusion] --> X[optional reranker] --> H[hits + citations]
```

## Key files
| File | What it does |
|---|---|
| `scripts/corpus/fetch_postgres_docs.py` | polite download of PostgreSQL docs (other sources via sparse git checkout) |
| `resolveops/rag/loaders.py` | per-source parsing (Markdown front matter, Postgres HTML) |
| `resolveops/rag/synthetic.py` | incident notes from resolved bugs (with the **leakage guard**), runbooks, red-team docs |
| `resolveops/rag/ingest.py` | redact → cap → ledger → chunk (**measured in the embedding model's tokenizer**) → embed → store |
| `resolveops/rag/retrieve.py` | BM25, dense, hybrid (RRF), rerank; ACL before ranking; `DOC-…#chunk@v1` citations |
| `eval/build_retrieval_set.py` | 56 labelled queries (bug, public, **hand-written hard paraphrases**) |
| `resolveops/rag/experiment.py` | Hit@k, Recall@k, MRR per configuration |

## New concepts (with .NET/Azure comparisons)
| Concept | Plain English | Comparison |
|---|---|---|
| Chunking | Cutting documents into overlapping pieces small enough to embed and to fit in a prompt | Azure AI Search "text split" skill |
| BM25 | Keyword relevance score | Lucene/AI Search full-text scoring |
| Dense retrieval | Find chunks whose meaning-vector is closest to the question's | AI Search vector query |
| RRF (Reciprocal Rank Fusion) | Merge two ranked lists by summing 1/(60 + rank) | AI Search hybrid ranking uses RRF too |
| Cross-encoder reranker | Small model rescoring (question, passage) pairs | AI Search semantic ranker |
| MRR | How high the first right answer sits (1 = top, 0.5 = second) | — |
| Provenance ledger | Where each document came from, its licence, checksum and version | data lineage in Purview |

## Results (from `results/retrieval_report.md`)
- **Easy bug queries:** near-ceiling for every method. They share wording with the synthetic notes, so the **hard paraphrase set** is what separates the methods.
- **Hard set:** keyword search falls to MRR 0.61. **Hybrid at 256 tokens** is best overall (MRR 0.941 on all queries, 0.825 on hard ones) at 31 ms.
- **Reranker:** helps on public how-to questions (MRR 1.00) but hurts on paraphrased bug symptoms, and once ranked a **red-team document first**. So it is off by default.
- **Decision (D-035):** the agent's `search_knowledge` tool uses 256-token chunks, hybrid search, top 5.

## Two bugs we hit (and what they taught us)
1. **Chunks rejected by the embeddings server (HTTP 422).** Our token estimate (based on GPT's tokenizer) under-counted code-heavy text for
   bge's tokenizer (553 vs 377). Fix: measure chunks with the **embedding model's own tokenizer**.
2. **Lost git metadata.** On macOS, `find -delete` silently disables `-prune`, so cleanup removed the `.git` metadata of two clones. The source commit
   IDs had been recorded beforehand (`data/corpus/source_commits.txt`).

## Likely examiner questions
1. *Why measure retrieval separately?* With a weak generator, a bad answer can come from bad search or bad reasoning. Recall@k separates them.
2. *Why is your bug-query recall almost perfect?* The synthetic notes share wording with the tickets. We said so and added a hand-written hard set.
3. *Why not use the reranker, if the course requires one?* We implemented and measured it. On our data it lowered hard-set MRR and promoted a red-team document, so it is optional, an evidence-based decision.
4. *How do you stop the copilot seeing another project's incidents?* Incident notes carry project ACLs, and the filter runs **before** ranking in both BM25 and pgvector.
5. *How do you avoid the answer key leaking into the corpus?* No incident note is written for any bug the gold set grades; a unit test enforces it.

## Try it
```bash
cd ~/dev/resolveops && .venv/bin/python -c "from resolveops.rag.retrieve import Retriever; [print(h.rank, h.citation, h.title[:60]) for h in Retriever('c256').search('payments time out after release, connection pool', mode='hybrid', k=5, projects=['Alpha'])]"
```
```bash
cd ~/dev/resolveops && column -s, -t < data/corpus/PROVENANCE.csv | head -5
```
