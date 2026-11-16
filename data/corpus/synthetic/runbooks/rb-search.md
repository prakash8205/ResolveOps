# Runbook: Search (Beta) — SYNTHETIC
Owner team: Search.
- **Slow queries**: check the slow-query log for leading-wildcard `ILIKE '%term%'` patterns that bypass indexes; use the n-gram/trigram index.
- **New items missing from search**: check the catalogue→search indexer: HTTP 401 from the search cluster means its service token expired. Indexer errors must be logged at ERROR, not DEBUG.
- **HTTP 500 on special characters**: escape reserved query-parser characters (`&`, `%`, `+`, `:`).
