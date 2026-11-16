# Glossary

Plain-English definitions, with a .NET/Azure comparison where useful. Updated every phase.

| Term | Meaning | .NET / Azure analogy |
|---|---|---|
| Homebrew | Mac package manager | winget / Chocolatey |
| keg-only | Homebrew package installed but not on PATH by default | side-by-side SDK versions |
| venv / `.venv` | Project-private Python package folder | per-project NuGet restore |
| pip | Python package installer | NuGet CLI |
| requirements.txt / lock | Direct pins / full transitive pins | `.csproj` PackageReferences / `packages.lock.json` |
| pytest, marker | Test runner; tag to select tests | xUnit, `[Trait]` |
| `.env` | Local secrets/config file (never committed) | user-secrets / Key Vault refs |
| OpenAI-compatible | Server using the OpenAI chat JSON format | same OpenAPI contract, different vendor |
| Token | ~¾ of a word; unit of model input/output and of limits | request units (RU) |
| Context window | Max tokens in+out per call (8,192 here) | max request body size |
| Thinking / `<think>` | Qwen3's optional visible reasoning before the answer | — |
| Embedding | Vector of numbers encoding meaning (384 dims here) | Azure OpenAI embeddings |
| pgvector | Postgres vector type + similarity operators (`<=>` cosine, `<->` L2) | AI Search vector field |
| BM25 | Classic keyword relevance ranking | Lucene/AI Search full-text scoring |
| Cross-encoder reranker | Model scoring (query, doc) pairs jointly for precise ordering | AI Search semantic ranker |
| CA certificate | File that tells a client which server certificates to trust | trusted root cert store |
| Ollama | Local runner for small open models | Azurite-style local emulator |
