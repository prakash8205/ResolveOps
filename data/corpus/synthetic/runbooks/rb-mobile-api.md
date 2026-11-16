# Runbook: Mobile API (Beta) — SYNTHETIC
Owner team: Mobile.
- **App crashes on launch / 500 on /v2/profile**: check for new non-nullable DTO fields that legacy accounts do not have; backfill or default them.
- **HTTP 429 for mobile users**: check the rate-limit key. IP-based limits break behind carrier-grade NAT; key on user/device.
- **PII in logs**: request-body logging must be disabled in production; use the redaction middleware and purge affected indices (privacy incident process).
