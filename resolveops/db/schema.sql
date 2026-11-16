-- ResolveOps application schema. Re-runnable (create if not exists). Later phases append tables.
create schema if not exists resolveops;

-- Current snapshot of each work item, synced from the WorkItemSource (ADO is the system of record).
create table if not exists resolveops.bugs (
    project          text not null,
    work_item_id     integer not null,
    rev              integer not null,
    title            text not null,
    state            text not null,
    canonical_status text,
    priority         integer,
    severity         text,
    area_path        text,
    assigned_to      text,
    tags             text[] not null default '{}',
    blocked          boolean not null default false,
    created_at       timestamptz,
    changed_at       timestamptz,
    resolved_at      timestamptz,
    closed_at        timestamptz,
    raw_fields       jsonb not null,
    synced_at        timestamptz not null default now(),
    primary key (project, work_item_id)
);
create index if not exists bugs_state_idx on resolveops.bugs (project, state);

-- Immutable field-change events derived from ADO revision history (PRD section 3.3 / 7).
create table if not exists resolveops.bug_events (
    event_id      text primary key,               -- {project}:{id}:{rev}:{field}  (dedup key)
    project       text not null,
    work_item_id  integer not null,
    rev           integer not null,
    field         text not null,
    old_value     text,
    new_value     text,
    old_status    text,                            -- canonical (for System.State events)
    new_status    text,
    is_reopen     boolean not null default false,
    actor         text,
    occurred_at   timestamptz not null,           -- System.ChangedDate of the revision
    ingested_at   timestamptz not null default now()
);
create index if not exists bug_events_time_idx on resolveops.bug_events (project, occurred_at);
create index if not exists bug_events_item_idx on resolveops.bug_events (project, work_item_id);

create table if not exists resolveops.sync_state (
    project     text primary key,
    cursor      timestamptz,
    last_run_at timestamptz,
    last_mode   text,
    items_synced integer default 0
);

-- Service-hook deliveries received from ADO (or the mock). Idempotent on delivery id.
create table if not exists resolveops.webhook_inbox (
    delivery_id   text primary key,
    event_type    text not null,
    project       text,
    work_item_id  integer,
    rev           integer,
    received_at   timestamptz not null default now(),
    processed_at  timestamptz,
    error         text
);

-- Local identities (AUTH_MODE=local). Seeded in Phase 5 from .env demo passwords.
create table if not exists resolveops.users (
    username      text primary key,
    display_name  text not null,
    email         text,
    password_hash text not null,
    roles         text[] not null,
    projects      text[] not null default '{}',
    active        boolean not null default true,
    created_at    timestamptz not null default now()
);

-- ---------------------------------------------------------------- knowledge base (Phase 2)
create extension if not exists vector;

create table if not exists resolveops.knowledge_documents (
    doc_id           text primary key,
    source           text not null,                  -- k8s | azure | postgres | owasp | incident | runbook | redteam
    source_type      text not null,                  -- public | synthetic
    title            text not null,
    url              text,
    licence          text not null,
    version          integer not null default 1,
    sha256           text not null,
    projects         text[] not null default '{}',   -- ACL: empty = visible to every project
    redaction_status text not null,
    injection_test   boolean not null default false,
    n_tokens         integer,
    text             text not null,
    ingested_at      timestamptz not null default now()
);

create table if not exists resolveops.knowledge_chunks (
    chunk_id     text primary key,                   -- <doc_id>#<config>-<ord>
    doc_id       text not null references resolveops.knowledge_documents(doc_id) on delete cascade,
    config       text not null,                      -- c256 | c450
    ord          integer not null,
    text         text not null,
    n_tokens     integer not null,
    embedding    vector(384)
);
create index if not exists knowledge_chunks_cfg_idx on resolveops.knowledge_chunks (config);

-- ---------------------------------------------------------------- approvals (Phase 5)
-- Every change to Azure DevOps proposed through ResolveOps waits here for a Manager's decision.
create table if not exists resolveops.approvals (
    approval_id     text primary key,
    project         text not null,
    work_item_id    integer not null,
    kind            text not null check (kind in ('comment', 'fields')),
    changes         jsonb not null default '{}',
    comment         text,
    reason          text not null,
    expected_rev    integer,
    source          text not null default 'user',          -- user | agent (suggested by the copilot)
    proposed_by     text not null,
    proposed_at     timestamptz not null default now(),
    status          text not null default 'pending'
                    check (status in ('pending', 'approved', 'rejected', 'failed')),
    decided_by      text,
    decided_at      timestamptz,
    decision_reason text,
    applied_rev     integer,
    apply_error     text
);
create index if not exists approvals_status_idx on resolveops.approvals (status, project);
