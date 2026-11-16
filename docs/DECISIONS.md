# Decision log

Short architecture decision records (ADR-style). Newest last.

| # | Date | Decision | Why | Alternatives rejected |
|---|---|---|---|---|
| D-001 | 2026-11-16 | Native Homebrew services for dev (Postgres, Ollama); Docker only in Phase 5 | 8 GB RAM; Docker Desktop VM reserves ~2 GB | Docker Compose for dev |
| D-002 | 2026-11-16 | PostgreSQL 17.12 + Homebrew pgvector 0.8.7 (changed from planned PG16, approved by user) | Homebrew pgvector bottle targets PG17/18 only; source build for PG16 did not complete. Phase 5 uses `pgvector/pgvector:pg17` | PG16 + source-built pgvector |
| D-003 | 2026-11-16 | Homebrew Python 3.11 + `.venv`, not Anaconda base | Isolation and reproducibility for teammates | Conda env |
| D-004 | 2026-11-16 | Use `bcrypt` directly for password hashing | passlib 1.7.4 unmaintained, incompatible with bcrypt 5 | passlib |
| D-005 | 2026-11-16 | Trust course self-signed CAs via `verify=<ca file>` | Keeps TLS verification on | `verify=False` |
| D-006 | 2026-11-16 | Embeddings auth = `Authorization: Bearer <key>` | Verified: `X-API-Key`/`api-key` return 401 | — |
| D-007 | 2026-11-16 | Always send `chat_template_kwargs.enable_thinking=False` and strip `<think>` defensively | Probe showed server returns no thinking in any mode (appears disabled server-side); sending the flag is harmless and protects us if the server config changes. Re-verify with a harder prompt in Week 1 baseline. | Rely on `/no_think` only |
| D-008 | 2026-11-16 | Log every LLM call's tokens to `results/usage_log.csv` | Shared group key; cost reporting | — |
