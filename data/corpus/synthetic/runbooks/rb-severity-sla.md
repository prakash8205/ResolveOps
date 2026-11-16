# Policy: Severity and SLA — SYNTHETIC (mirrors docs/SPEC.md §4)
Severity 1: production outage or core flow failing for a segment with no workaround, or a security control bypassed. Severity 2: core function degraded or wrong at scale, or internal privacy exposure. Severity 3: non-core issue with workaround. Severity 4: cosmetic.
Resolution SLA by contractual priority: P1 24 h, P2 72 h, P3 240 h, P4 720 h; at risk at 75%. Escalate when severity 1 or SLA breached.
