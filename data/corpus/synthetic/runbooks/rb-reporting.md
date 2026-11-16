# Runbook: Reporting (Beta) — SYNTHETIC
Owner team: Reporting.
- **Totals disagree with ledger**: look for joins that fan out (one row per order line) before aggregation; aggregate per order first.
- **CSV export timeout (60 s)**: large exports must run as background jobs with a download link, not inside the request.
- **Charts blank in one browser**: check the browser console for unsupported APIs (e.g. `Intl.Segmenter`) and add polyfills.
