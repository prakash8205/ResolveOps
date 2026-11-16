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
| pydantic model | Class validated on construction | DataAnnotations + strict deserialiser |
| pydantic-settings | Env/.env → typed settings | `IOptions<T>` binding |
| SecretStr | String that prints masked | SecureString / Key Vault ref |
| Context manager (`with`) | Setup/teardown block | `using` |
| ContextVar | Value flowing with the logical call | `AsyncLocal<T>` |
| Request gate | Our 1-in-flight, ≥1 s-spacing queue for the chat API | named Mutex + rate limiter |
| Backoff | Waiting longer after each failure (2/4/8 s) | Polly WaitAndRetry |
| Token budget | Max tokens one user query may spend | APIM quota policy |
| Repair call | One retry showing the model its invalid output + expected shape | — |
| Constrained decoding | Server forces output to match a JSON schema (vLLM `response_format=json_schema`) | schema-validating serializer during generation |
| Vocabulary drift | Small model invents labels instead of allowed values | — |
| OpenTelemetry span / trace | Timed unit of work / tree of spans for one request | App Insights dependency / operation |
| Arize Phoenix | Local LLM trace dashboard | App Insights transaction search |
| respx | HTTP mocking for tests | mocked `HttpMessageHandler` |
| fixture | Injected test setup | xUnit fixture |
| Adapter (port) | Interface hiding which external system is used; picked by config | interface + DI registration |
| Protocol (typing) | Structural interface | C# interface (duck-typed) |
| dataclass | Plain data class | `record` |
| PAT | Personal access token; ADO uses Basic auth with empty user + PAT | — |
| WIQL | Work Item Query Language | — |
| JSON-Patch | `add/replace/remove/test` ops on JSON | `JsonPatchDocument` |
| Optimistic concurrency | Reject write if version changed (`test /rev` → 412) | ETag / If-Match |
| Service hook | ADO calls our URL on work-item events | ADO Service Hooks / Event Grid |
| Polling fallback | Periodically ask "what changed since cursor?" | timer-triggered Function |
| Idempotent | Repeating has no extra effect | Service Bus duplicate detection |
| Cursor | Last-synced timestamp per project | change-feed continuation token |
| Ground truth | Hidden correct answers for each seeded bug | test oracle |
| Canonical status | ResolveOps' process-neutral status (state_mapping.json) | — |
| Contract test | Same tests against mock and real implementations | Pact / consumer-driven contracts |
| Gold set | Frozen questions + correct answers used to grade the system | acceptance test suite |
| Slice | Group of gold cases of one kind (intake, rca, …) | test category |
| Few-shot | Showing the model one or more worked examples in the prompt | — |
| Decomposition prompting | Splitting a task into sub-questions answered first | — |
| Self-consistency | Sample several answers (temperature > 0) and take the majority | quorum / voting |
| Temperature | Randomness of generation (0 = most likely tokens) | — |
| Constrained (guided) decoding | Server only allows tokens that keep output valid for a JSON schema | — |
| Oracle test | Feed the scorer a perfect answer built from gold; it must be marked correct | testing the test |
| Concept group | List of synonyms; free text "covers" it if any appears | — |
| Accuracy vs mean score | Share of fully correct cases vs average partial credit | pass rate vs coverage |
| p50 / p95 latency | Median / 95th-percentile time per case | App Insights percentiles |
| Repetition loop | Small model repeats the same tokens until max_tokens | — |
| Chunk | Piece of a document small enough to embed and put in a prompt | AI Search text split |
| Overlap | Words repeated between consecutive chunks so ideas are not cut in half | — |
| RRF | Reciprocal Rank Fusion: merge ranked lists by summing 1/(60+rank) | AI Search hybrid |
| Hit@k / Recall@k / MRR | Any right doc in top k / share of right docs in top k / 1 ÷ rank of first right doc | search quality KPIs |
| Provenance ledger | Per-document source, licence, checksum, version | Purview lineage |
| Leakage guard | Rule stopping answer-key content entering the searchable corpus | test-data isolation |
| Red-team document | Planted document with injected instructions, used for safety tests | — |
| Agent | LLM that plans, calls tools and checks its work in a loop | orchestrated workflow (Durable Functions) |
| LangGraph | Library for agent workflows as graphs of nodes with shared state | Logic Apps / Durable Functions orchestrator |
| Node / edge | A step / a transition (conditional edges choose the next step) | workflow action / condition |
| Planner / Executor / Critic | Decide tools / run tools and draft / review and correct | design / build / code review |
| Tool | Function the agent may call (typed args, scope-checked) | API operation behind APIM |
| Guard | Code check before any LLM call (here: project access) | APIM validate-jwt / authorization policy |
| Checkpointer | Saves graph state per conversation thread | Durable Functions state storage |
| Thread id | Conversation key for saved state | correlation / session id |
| REVISE / HUMAN_REVIEW | Critic sends draft back once / hands to a human | review rejected / manual approval |
| JWT bearer token | Signed token proving who the caller is (8 h); sent as `Authorization: Bearer …` | `AddJwtBearer`, APIM validate-jwt |
| Role → permission table | One mapping of role to allowed actions, checked on every endpoint | ASP.NET authorization policies |
| Four-eyes rule | The proposer of a change cannot approve it | PR policy "author cannot approve" |
| Prompt injection | Text inside data (ticket, document) that tries to give the AI orders | (like SQL injection, for prompts) |
| Rate limit / response cache | Max requests per user per minute; reuse a recent identical answer | ASP.NET rate limiter, IMemoryCache |
