# Runbook: Release and rollback — SYNTHETIC
- Every release item needs: linked bug, QA Verified state, rollback step, owner.
- Rollback checklist per item: (1) previous artefact/config version identified, (2) database changes backward-compatible or reverse script reviewed, (3) feature flag to disable, (4) smoke test after rollback.
- The Release Manager approves go/no-go. Automated assistants may prepare the checklist but never approve or trigger a deployment.
