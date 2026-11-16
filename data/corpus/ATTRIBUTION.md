# Knowledge-base attribution

The ResolveOps knowledge base (built by `resolveops/rag/ingest.py`) contains excerpts of the following
works. Each document's exact URL, licence, retrieval date and checksum is listed in `PROVENANCE.csv`.
Documents were converted to plain text, lightly cleaned (markup removed), redacted for secrets and personal data,
truncated to 4,000 tokens and split into chunks. These are modifications of the original works.

| Source | Copyright / licence | Snapshot |
|---|---|---|
| Kubernetes documentation, https://kubernetes.io/docs/ | © The Kubernetes Authors, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | github.com/kubernetes/website @ 48a1f06 (2026-11-16) |
| Microsoft Azure documentation, https://learn.microsoft.com/azure/ | © Microsoft Corporation, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | github.com/MicrosoftDocs/azure-docs @ 2acd0be (2026-11-12) |
| PostgreSQL 17 documentation, https://www.postgresql.org/docs/17/ | © The PostgreSQL Global Development Group, [PostgreSQL Licence](https://www.postgresql.org/about/licence/) | retrieved 2026-11-16 |
| OWASP Cheat Sheet Series, https://cheatsheetseries.owasp.org/ | © OWASP Foundation, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) | github.com/OWASP/CheatSheetSeries @ 5f2a48a (2026-11-15) |
| Incident notes, runbooks and red-team documents | Synthetic, written for this capstone (labelled `source_type=synthetic`) | this repository |

The derived OWASP excerpts are shared under CC BY-SA 4.0. No endorsement by the original authors is implied.
