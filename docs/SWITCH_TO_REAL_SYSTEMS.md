# Switching from mock systems to real ones

ResolveOps reaches every external system through an adapter chosen in `.env`
(`resolveops/integrations/factory.py`). Moving to real systems is a **configuration change, not a
code change**. Then you run the same contract tests against the new target.

| System | Interface | Now (mock) | Later (real) | Key |
|---|---|---|---|---|
| Work items | `WorkItemSource` | `devops_mock` service (ADO-shaped REST) | Azure DevOps Services / Server | `ADO_MODE` |
| Code | `CodeRepoSource` | `data/mock_repo` | local read-only clone | `GIT_MODE` |
| Logs | `LogSource` | `data/mock_logs` (redacted on read) | Azure Monitor / Log Analytics (stub) | `LOG_MODE` |
| Mail | `NotificationSender` | preview files in `data/outbox` | SMTP (stub, deliberately disabled) | `MAIL_MODE` |
| Identity | `IdentityProvider` | local users, bcrypt + JWT | Microsoft Entra ID (OIDC, stub) | `AUTH_MODE` |

---

## 1. Azure DevOps (work items)

The mock mirrors the real REST contract (`api-version=7.1`, real field reference names, PAT Basic
auth, ADO error bodies, the `revisedDate = 9999-01-01` quirk). `AdoRestWorkItemSource` is the
**same class** for both. Only the URL, organisation, project and PAT change.

### 1.1 Create the PAT
Azure DevOps → *User settings* → *Personal access tokens* → *New token*:

| Purpose | Scope to tick | Notes |
|---|---|---|
| **MVP (read-only)** | **Work Items: Read** (`vso.work`) | Enough for sync, triage, RCA, reports |
| List projects (optional) | Project and Team: Read (`vso.project`) | Used only by connectivity checks |
| Approved writes (later, sandbox project only) | Work Items: Read & write (`vso.work_write`) | Also set `ADO_ALLOW_WRITES=true`; every write still needs an approval id |

Use a short expiry (30–90 days) and the narrowest organisation possible. Store the PAT only in `.env`
(or Key Vault in production). Never paste it into chat, tickets or screenshots.

### 1.2 `.env` changes
```dotenv
ADO_MODE=real
ADO_BASE_URL=https://dev.azure.com          # ADO Server: https://<server>/<collection>
ADO_ORG=<your-organisation>
ADO_PROJECT=<default project>
ADO_PROJECTS=<project1>,<project2>
ADO_PAT=<the PAT from 1.1>
ADO_API_VERSION=7.1
ADO_COMMENTS_API_VERSION=7.1-preview.4
ADO_ALLOW_WRITES=false                      # keep false for the MVP
# ADO_CA_CERT=certs/<corp-ca>.crt           # only for ADO Server behind a private CA
```

### 1.3 Map your process states
Real organisations use their own states. Edit `config/state_mapping.json`:
- `states`: each ADO state → canonical status (New, Triaged, In Progress, Fixed, QA Pending, QA Verified, Closed, …)
- `categories`: which states are *open*, *resolved*, *closed*, *removed*. "Reopened" is derived from a transition resolved/closed → open.
- `fixed_states`, `qa_verified_states`, `closed_states`: these drive the evening report counts.

Get the real state list from *Organization settings → Process → <process> → Bug → States*.
Custom fields used by the demo (`Custom.Environment`, `Custom.CustomerImpact`, `Custom.Blocked`) are
optional: the adapter treats missing fields as empty.

### 1.4 Connectivity test
```bash
set -a; source .env; set +a
curl -s -u ":$ADO_PAT" "$ADO_BASE_URL/$ADO_ORG/_apis/projects?api-version=7.1" | python3 -m json.tool | head -20
```
```bash
curl -s -u ":$ADO_PAT" -H "Content-Type: application/json" "$ADO_BASE_URL/$ADO_ORG/$ADO_PROJECT/_apis/wit/wiql?api-version=7.1&\$top=5" -d '{"query":"SELECT [System.Id] FROM WorkItems WHERE [System.TeamProject] = @project AND [System.WorkItemType] = '"'"'Bug'"'"'"}'
```
```bash
ADO_CONTRACT_TARGET=env .venv/bin/pytest -m contract -v
```
The contract suite runs the same 14 checks it runs against the mock. Write checks are skipped
unless you set `ADO_ALLOW_WRITES=true` **and** `ADO_CONTRACT_SANDBOX_ITEM=<id of a throw-away bug in a sandbox project>`.

### 1.5 Service hook (event push) and polling fallback
*Project settings → Service hooks → + → Web Hooks*:
- Trigger: **Work item created**, and a second subscription for **Work item updated**. Filter: Work item type = Bug.
- URL: `https://<public-host>/api/v1/hooks/ado`. ADO must be able to reach it, so on a laptop use a tunnel such as Dev Tunnels or ngrok.
- Basic auth username / password: `ADO_WEBHOOK_USER` / `ADO_WEBHOOK_PASSWORD` from `.env`.
- Resource details to send: *All*; messages: *None* (we only need the ids; data is re-read via the API).

If hooks cannot be configured, or one is missed, run the polling fallback (idempotent):
```bash
.venv/bin/python -m resolveops.integrations.sync --poll 300
```

### 1.6 Known differences between the mock and real ADO
| Area | Mock | Real ADO | Impact |
|---|---|---|---|
| WIQL | AND-only subset (=, <>, <, >, IN, UNDER, CONTAINS, @Today/@project/@Me) | Full WIQL | Our adapter only generates the subset, so no change is needed |
| Work item types | Bug only | All types | Adapter filters `WorkItemType = 'Bug'` |
| Rate limiting | none | TSTU-based throttling, `Retry-After` header | Adapter honours `Retry-After`, otherwise 2/4/8 s backoff |
| Identities | `uniqueName` = e-mail | `uniqueName` = UPN | No change needed |
| Attachments | metadata only | downloadable | `LogSource` stays the route for logs |
| Scope errors | 401 for missing write scope | 401 / 403 | Both map to typed errors |

---

## 2. Code repository (`GIT_MODE`)
```dotenv
GIT_MODE=git
GIT_REPO_PATH=/path/to/local/read-only/clone
```
The adapter only lists, reads and searches files under that path. It blocks `../` traversal and
hidden files, and never writes or runs git commands. For Azure Repos without a local clone, add an
`AzureReposCodeRepo` that uses the *Git – Items* REST API with a PAT scoped **Code: Read** (`vso.code`).

## 3. Logs (`LOG_MODE`)
`LOG_MODE=azure_monitor` is a stub today. To implement it:
- `pip install azure-monitor-query azure-identity`, and use `LogsQueryClient(DefaultAzureCredential())`.
- Grant the app identity the **Log Analytics Reader** role on the workspace.
- Use a fixed KQL template per question (time-bounded, `take 200`). Never accept free-form KQL from the model.
- Keep the redaction step (`observability/redaction.py`) on every returned line.

## 4. Mail (`MAIL_MODE`)
For the capstone, keep `MAIL_MODE=preview`: approved reports are written to `data/outbox/`, and no
e-mail leaves the machine. A production `SmtpNotificationSender` must enforce:
1. an approval id;
2. a recipient allowlist;
3. an idempotency key per (snapshot, recipient group);
4. a delivery audit row;
5. STARTTLS with credentials from a secret store.

```dotenv
MAIL_MODE=smtp
SMTP_HOST=smtp.office365.com
SMTP_PORT=587
SMTP_USER=resolveops@<domain>
SMTP_PASSWORD=<secret>
SMTP_STARTTLS=true
```

## 5. Identity: Microsoft Entra ID (`AUTH_MODE=entra`)
**App registration** (Entra admin centre → *App registrations* → *New registration*):

| Setting | Value |
|---|---|
| Name | `ResolveOps` |
| Supported account types | Single tenant |
| Platform | **Web** |
| Redirect URI | `http://localhost:8501/auth/callback` (dev), `https://<host>/auth/callback` (prod) |
| Front-channel logout URL | `https://<host>/logout` |
| Credentials | Client secret (dev) or certificate (prod) |
| API permissions (delegated) | `openid`, `profile`, `email`, `User.Read`; grant admin consent |
| Token configuration | Optional claim `email`; add **groups** claim (Security groups) if projects map to groups |
| App roles (*App roles* blade, allowed member types *Users/Groups*) | `Support.Engineer`, `Developer`, `QA.Engineer`, `Delivery.Manager`, `Project.Manager`, `Release.Manager`, `Admin` |
| Assignment | *Enterprise applications → ResolveOps → Users and groups*: assign users or groups to app roles. Set *Assignment required = Yes* |

**Project scoping**: create one security group per project (for example `RO-Project-Alpha`). The
groups claim (object ids) maps to projects through a config table. This mirrors the local
`users.projects` column.

```dotenv
AUTH_MODE=entra
ENTRA_TENANT_ID=<directory (tenant) id>
ENTRA_CLIENT_ID=<application (client) id>
ENTRA_CLIENT_SECRET=<secret>
ENTRA_REDIRECT_URI=https://<host>/auth/callback
```
Implementation plan for `EntraIdentityProvider`:
- Use `msal.ConfidentialClientApplication` with the authorization-code flow.
- Validate the ID token (issuer, audience, signature).
- Map `roles` → ResolveOps roles and `groups` → projects.
- Issue the same internal JWT as local mode.

Everything after login (RBAC checks, audit) is unchanged.

---

## 6. Switch-over checklist
- [ ] PAT created with **Work Items: Read** only; expiry set; stored in `.env` only
- [ ] `.env`: `ADO_MODE=real`, `ADO_BASE_URL`, `ADO_ORG`, `ADO_PROJECT(S)`, `ADO_PAT`; `ADO_ALLOW_WRITES=false`
- [ ] `config/state_mapping.json` updated to the organisation's Bug states, and signed off by the PM (PRD §15)
- [ ] `curl` connectivity checks (1.4) return projects and work item ids
- [ ] `ADO_CONTRACT_TARGET=env .venv/bin/pytest -m contract -v` passes (writes skipped)
- [ ] First full sync: `.venv/bin/python -m resolveops.integrations.sync --full`; check the counts against an ADO query
- [ ] Service hooks created (created + updated), with Basic auth matching `ADO_WEBHOOK_*`; test delivery shows 202
- [ ] Polling fallback scheduled (`--poll 300`) in case hooks fail
- [ ] Optional: `GIT_MODE=git` pointing at a read-only clone
- [ ] Optional: Entra app registration done, `AUTH_MODE=entra`, roles assigned, login tested for every role
- [ ] `MAIL_MODE` stays `preview` until recipient allowlist and approval workflow are signed off
- [ ] Re-run evaluation on the real data, and label those results separately from the synthetic benchmark
