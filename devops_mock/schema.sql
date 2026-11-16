-- Mock Azure DevOps (Boards) storage. Own schema: ado_mock. Re-runnable.
-- Work item fields are stored as JSONB keyed by the REAL ADO reference names
-- (System.Title, Microsoft.VSTS.Common.Priority, ...) so the REST layer can return them verbatim.

create schema if not exists ado_mock;

create table if not exists ado_mock.projects (
    id          uuid primary key,
    name        text unique not null,
    description text
);

create table if not exists ado_mock.identities (
    id           uuid primary key,
    display_name text not null,
    unique_name  text unique not null,          -- e.g. priya.nair@resolveops.example
    team         text,
    role         text
);

create table if not exists ado_mock.work_items (
    id          integer primary key,
    project     text not null references ado_mock.projects(name),
    rev         integer not null default 1,
    fields      jsonb not null,
    relations   jsonb not null default '[]'::jsonb
);
create index if not exists work_items_state_idx   on ado_mock.work_items ((fields->>'System.State'));
create index if not exists work_items_changed_idx on ado_mock.work_items ((fields->>'System.ChangedDate'));
create sequence if not exists ado_mock.work_item_id_seq start 1000;

-- One row per revision (what GET .../updates returns). fields = {"Field": {"oldValue":..,"newValue":..}}
create table if not exists ado_mock.work_item_updates (
    work_item_id integer not null references ado_mock.work_items(id) on delete cascade,
    rev          integer not null,
    revised_by   uuid references ado_mock.identities(id),
    changed_at   timestamptz not null,
    fields       jsonb not null,
    primary key (work_item_id, rev)
);

create table if not exists ado_mock.comments (
    id           serial primary key,
    work_item_id integer not null references ado_mock.work_items(id) on delete cascade,
    text         text not null,
    created_by   uuid references ado_mock.identities(id),
    created_at   timestamptz not null
);
create index if not exists comments_wi_idx on ado_mock.comments (work_item_id);

-- Personal access tokens: only a SHA-256 hash is stored; plaintext lives in .env.
create table if not exists ado_mock.pats (
    token_sha256 text primary key,
    name         text not null,
    identity_id  uuid references ado_mock.identities(id),
    scopes       text[] not null                 -- vso.work (read) / vso.work_write (read+write)
);

-- Service hooks (ADO: Project settings > Service hooks > Web Hooks)
create table if not exists ado_mock.hook_subscriptions (
    id            uuid primary key,
    event_type    text not null,                 -- workitem.created | workitem.updated
    url           text not null,
    basic_user    text,
    basic_password text,
    created_at    timestamptz not null default now()
);

create table if not exists ado_mock.hook_deliveries (
    id              bigserial primary key,
    subscription_id uuid references ado_mock.hook_subscriptions(id) on delete cascade,
    event_type      text not null,
    work_item_id    integer,
    rev             integer,
    status_code     integer,
    error           text,
    attempts        integer not null default 0,
    delivered_at    timestamptz not null default now()
);
