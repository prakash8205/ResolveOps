# Runbook: Notifications (Alpha) — SYNTHETIC
Owner team: Notifications.
- **E-mails delayed**: check queue lag of `notify-email-consumer` and the number of consumer replicas; check autoscaler status. Lag above 5,000 messages needs scaling.
- **Garbled SMS characters**: verify the SMS encoding (GSM-7 vs UCS-2) for non-Latin names.
- **Missing push for a locale**: check the template registry for the event/locale pair and the fallback chain.
