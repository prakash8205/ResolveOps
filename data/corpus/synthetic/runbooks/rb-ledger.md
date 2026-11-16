# Runbook: Ledger (Alpha) — SYNTHETIC
Owner team: Ledger.
- **Reconciliation mismatch**: compare business-day cutoffs (ledger vs acquirer settlement time zone). Mismatches clustered after 18:30 IST point to a UTC/IST day boundary issue.
- **Nightly EOD batch OutOfMemoryError**: check heap usage and whether repositories load whole days into memory; use paged/streamed reads.
- **Deadlock (SQLSTATE 40P01)**: inspect lock order in transfer posting; locks must be taken in a consistent (ascending account id) order. Check `pg_locks` and the PostgreSQL deadlock log entries.
Never run manual DELETE/UPDATE on ledger tables in production; corrections go through a reviewed script and change approval.
