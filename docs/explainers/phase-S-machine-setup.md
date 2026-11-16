# Phase S — Machine setup

## 1. What we built
We turned a bare MacBook into a development workstation for ResolveOps AI: a package manager (Homebrew), a private Python 3.11 environment (`.venv`) with every library pinned, a local PostgreSQL 17 database, an optional offline model (Ollama + `qwen2.5:3b`), and a test file that proves the machine can talk to every external dependency. **Analogy:** before a new hire writes code, IT images the laptop, installs Visual Studio + SQL Server Developer Edition, and runs a "can you reach the build server and the database?" checklist. That is this phase.

## 2. Why it is needed
- Track B gives us only two remote services: a chat endpoint (Qwen3-8B) and an embeddings endpoint. If either is unreachable — wrong certificate, wrong key header, firewall — every later phase fails in confusing ways. Connectivity tests catch it on day one.
- The RAG phase needs a vector store (pgvector), BM25 and a reranker; the agent phase needs Postgres checkpointing. All must run on 8 GB RAM, so we chose native tools over Docker for development.
- Pinning versions (`requirements.txt`) makes results reproducible for the five teammates — the course grades rigour.

## 3. How it works
```mermaid
flowchart LR
  subgraph Mac["MacBook (8 GB)"]
    V[".venv (Python 3.11)<br/>openai, httpx, langgraph,<br/>sentence-transformers..."]
    PG[("PostgreSQL 17<br/>db: resolveops<br/>+ pgvector")]
    RR["Cross-encoder reranker<br/>(CPU, cached)"]
    OL["Ollama qwen2.5:3b<br/>(stopped; fallback only)"]
  end
  V -- "HTTPS + CA vm04" --> CHAT["Course chat API<br/>Qwen/Qwen3-8B"]
  V -- "HTTPS + CA vm02" --> EMB["Course embeddings API<br/>bge-small-en-v1.5 (384-d)"]
  V --> PG
  V --> RR
```
Steps: (1) install Homebrew; (2) `brew install python@3.11 postgresql@17 pgvector ollama`; (3) `brew services start postgresql@17`, `createdb resolveops`; (4) `python3.11 -m venv .venv` and `pip install`; (5) `pytest -m connectivity`.

## 4. Key files
**`tests/test_connectivity.py`**
| Line(s) | What it means |
|---|---|
| `load_dotenv(ROOT / ".env")` | Reads `KEY=value` lines from `.env` into environment variables — like `IConfiguration` reading user-secrets. We pass an explicit path because `load_dotenv()` with no argument fails when run from a here-doc/REPL. |
| `pytestmark = pytest.mark.connectivity` | Tags every test in the file so `pytest -m connectivity` runs only these (like an xUnit `[Trait]`). |
| `verify=_cert("EMBED_CA_CERT")` | The course servers use a self-signed certificate. Instead of disabling TLS checks we tell httpx to trust exactly that CA file — like importing a root cert into the Windows trust store, but scoped to one client. |
| `headers = {"Authorization": f"Bearer ..."}` | The embeddings API expects a bearer token (we verified `X-API-Key` / `api-key` are rejected). |
| `OpenAI(base_url=..., http_client=httpx.Client(verify=...))` | The official OpenAI SDK pointed at the course URL — "OpenAI-compatible" means same JSON shape, different server. |
| `extra_body={"chat_template_kwargs": {"enable_thinking": False}}` | Sends a non-standard field that vLLM passes into Qwen's chat template to turn off reasoning. |
| `re.sub(r"<think>.*?</think>", "", text, flags=re.S)` | Defensive: removes any reasoning block before `json.loads`, so a stray `<think>` never breaks parsing. |
| `_log_usage(...)` | Appends prompt/completion tokens to `results/usage_log.csv` — our shared-key budget ledger. |
| `"select '[1,0,0]'::vector <=> '[0,1,0]'::vector"` | `<=>` is pgvector's cosine-distance operator; orthogonal vectors give 1.0. |
| `CrossEncoder(...).predict([(q, d1), (q, d2)])` | A reranker reads query+document *together* and outputs a relevance score. |

**`requirements.txt`** — direct dependencies with exact versions (like `<PackageReference Version="x">`). **`requirements.lock.txt`** — every transitive package (like `packages.lock.json`).
**`pytest.ini`** — test discovery path and markers.

## 5. New concepts
| Concept | Plain English | .NET / Azure comparison |
|---|---|---|
| Homebrew | Command-line installer for Mac software | winget / Chocolatey |
| keg-only formula | Installed but not put on PATH (to avoid clashing versions) | Side-by-side SDKs selected via `global.json` |
| Virtual environment (`.venv`) | A project-private folder of Python packages | A project's own `bin/` + NuGet restore, not the GAC |
| `pip` | Python package installer | `dotnet add package` / NuGet |
| `.env` + python-dotenv | Secrets/config file loaded at start-up | User-secrets / App Service app settings |
| pytest | Test runner; plain `assert` statements | xUnit / NUnit |
| OpenAI-compatible API | Any server that speaks the OpenAI JSON format | A REST API that follows the same OpenAPI contract as another vendor |
| Embedding | A list of 384 numbers representing a text's meaning; similar texts → nearby vectors | — (think of a fingerprint for meaning) |
| pgvector | Postgres extension adding a `vector` column type and similarity search | Azure AI Search vector fields, but inside your own DB |
| Cross-encoder reranker | Small model that rescores the top search results more accurately | Azure AI Search semantic ranker |
| Qwen3 "thinking" | The model may write hidden reasoning in `<think>` tags before answering | — |
| Ollama | Runs small open models locally | A local emulator (like Azurite) for an LLM |

## 6. Design decisions and trade-offs
- **Native Postgres instead of Docker** — Docker Desktop's VM reserves ~2 GB on an 8 GB Mac. Native Postgres idles at ~30 MB. Docker comes back in Phase 5 only.
- **PostgreSQL 17 + Homebrew pgvector bottle, not PG16 + source build** — Homebrew's pgvector bottle only targets PG17/18; building it for PG16 needed an extra compile step that did not complete. PG17 is a drop-in for everything we use; Phase 5 will use the matching `pgvector/pgvector:pg17` image.
- **Homebrew Python, not Anaconda** — Anaconda's base env is shared with other work; a Homebrew 3.11 + `.venv` is isolated and is what teammates will reproduce from the README.
- **bcrypt directly, not passlib** — passlib 1.7.4 is unmaintained and breaks with bcrypt 5.
- **Reranker on CPU** — MiniLM-L-6 is ~90 MB and scores ~50 pairs in well under a second on Apple Silicon; no GPU needed.

## 7. Results so far
- `results/usage_log.csv` — tokens used by the Phase S probes and the chat connectivity test (all on the official course endpoint, model `Qwen/Qwen3-8B`).
- Thinking probe (rows `phaseS_thinking_probe`): with default, `enable_thinking=False`, `enable_thinking=True`, `/no_think` and `/think`, the server returned **no `<think>` block and no reasoning field**, 7 completion tokens each. Meaning: on this server thinking appears to be **disabled server-side**; we will confirm with a harder multi-step prompt in the Week 1 baseline before dropping it as an experiment variable.
- Connectivity: embeddings (384-d) ✅, chat JSON + usage ✅, reranker ✅, Postgres 17.12 + pgvector 0.8.7 ✅ (4/4 tests pass).

## 8. How to explain this to others
**Talk track (2 min):** "Our only model is a shared 8B model behind an HTTPS API with a strict limit of one request at a time for our whole group. Before writing any AI code we proved, with automated tests, that every dependency works from a laptop: the chat model returns valid JSON and reports token usage, the embeddings service returns 384-dimensional vectors, Postgres with pgvector can compute vector similarity, and a local reranker ranks a relevant document above an irrelevant one. Everything runs natively because we have 8 GB of RAM, versions are pinned so all six of us get identical results, and every token we spend is logged to a CSV because the key is shared."

**Examiner questions**
1. *Why not just disable TLS verification for the self-signed cert?* — That would accept any server, including a man-in-the-middle. We pin the course CA file instead (`verify=path`).
2. *Why log tokens from day one?* — The key is shared by six people with 1 concurrent request and 60 RPM; the ledger lets us attribute spend and report cost per query honestly.
3. *Why Postgres for vectors instead of a dedicated vector DB?* — One database for tickets, ACLs, checkpoints and vectors; ACL filtering can be a SQL `WHERE` before vector search; lighter on RAM.
4. *What is the reranker for if you already have embeddings?* — Embeddings compare query and document separately (fast, approximate); a cross-encoder reads them together (slower, more accurate) — we use it only on the top ~20 candidates.
5. *Why install Ollama if you can't report its numbers?* — Resilience during development only; config switches to it if the course endpoint is down, and reports are always regenerated on the official endpoint.

## 9. Try it yourself
```bash
cd ~/dev/resolveops && .venv/bin/pytest -m connectivity -v
```
```bash
psql resolveops -c "select '[1,2,3]'::vector <-> '[1,2,4]'::vector as euclidean_distance;"
```
```bash
column -s, -t < results/usage_log.csv
```
