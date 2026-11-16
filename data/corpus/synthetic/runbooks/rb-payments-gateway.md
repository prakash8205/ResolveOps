# Runbook: Payments Gateway (Alpha) — SYNTHETIC
Owner team: Payments. On-call rota: payments-oncall.
## Symptoms and first checks
- **HTTP 504 / gateway timeout on card authorisation**: check the payments-db connection pool dashboard (HikariCP `active`, `pending`, `timeout` counters). Pending > 0 for minutes means the pool is saturated. Compare the pool settings in `payments-gateway/db-config.yaml` with the previous release (`git diff` of the release tag).
- **3-D Secure loops back to checkout**: check ACS callback logs for `return_url host mismatch`; confirm the return URL registered with each card scheme matches the current payment domain.
- **Refund amount differs by one minor unit**: compare rounding modes between the charge path and RefundCalculator.
## Safe mitigations
Roll back a config-only change through the release pipeline; never edit production config by hand. Raise the pool size only within the database `max_connections` budget.
## Escalation
Severity 1 if card payments fail for a customer segment with no workaround: page the Payments lead and the Delivery Manager.
