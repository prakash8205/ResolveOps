"""Data access + business rules of the mock ADO service.

Mirrors real Azure DevOps behaviour that client code depends on:
- every change bumps System.Rev and appends a revision to .../updates
- state changes auto-stamp StateChangeDate / ActivatedDate / ResolvedDate / ClosedDate (+ By)
- invalid state transitions are rejected (RuleValidationException)
- JSON-Patch 'test' on /rev gives optimistic concurrency (HTTP 412 on mismatch)
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from psycopg import Connection
from psycopg.types.json import Jsonb

from devops_mock.process import DEFAULT_REASON, STATES, can_transition
from devops_mock.wiql import WiqlQuery, order_sql

READ_ONLY_FIELDS = {"System.Id", "System.Rev", "System.CreatedDate", "System.CreatedBy", "System.ChangedDate",
                    "System.ChangedBy", "System.TeamProject", "System.WorkItemType"}


class AdoError(Exception):
    def __init__(self, status: int, message: str, type_key: str) -> None:
        super().__init__(message)
        self.status, self.message, self.type_key = status, message, type_key


@dataclass
class Identity:
    id: str
    display_name: str
    unique_name: str

    def ref(self, base_url: str = "") -> dict:
        return {"displayName": self.display_name, "url": f"{base_url}/_apis/Identities/{self.id}",
                "id": self.id, "uniqueName": self.unique_name,
                "imageUrl": f"{base_url}/_apis/GraphProfile/MemberAvatars/{self.id}",
                "descriptor": f"aad.{self.id.replace('-', '')[:24]}"}


def iso(dt: datetime) -> str:
    """ADO timestamp format: UTC with milliseconds and 'Z'."""
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def now() -> datetime:
    return datetime.now(timezone.utc)


# ----------------------------------------------------------------------------- identities
def find_identity(conn: Connection, schema: str, value: str) -> Identity | None:
    """Accepts 'uniqueName', 'Display Name' or 'Display Name <uniqueName>' (like the ADO UI/API)."""
    value = (value or "").strip()
    if "<" in value and value.endswith(">"):
        value = value[value.index("<") + 1:-1]
    row = conn.execute(f"select id, display_name, unique_name from {schema}.identities "
                       f"where lower(unique_name) = lower(%s) or lower(display_name) = lower(%s) limit 1",
                       (value, value)).fetchone()
    return Identity(str(row["id"]), row["display_name"], row["unique_name"]) if row else None


def list_identities(conn: Connection, schema: str) -> list[dict]:
    return conn.execute(f"select id::text, display_name, unique_name, team, role from {schema}.identities "
                        f"order by display_name").fetchall()


# ----------------------------------------------------------------------------- reads
def project_exists(conn: Connection, schema: str, project: str) -> bool:
    return conn.execute(f"select 1 from {schema}.projects where lower(name)=lower(%s)", (project,)).fetchone() is not None


def get_item(conn: Connection, schema: str, wid: int) -> dict | None:
    return conn.execute(f"select id, project, rev, fields, relations from {schema}.work_items where id=%s",
                        (wid,)).fetchone()


def get_items(conn: Connection, schema: str, ids: list[int]) -> list[dict]:
    rows = conn.execute(f"select id, project, rev, fields, relations from {schema}.work_items where id = any(%s)",
                        (ids,)).fetchall()
    by_id = {r["id"]: r for r in rows}
    return [by_id[i] for i in ids if i in by_id]


def run_wiql(conn: Connection, schema: str, q: WiqlQuery, top: int | None) -> list[int]:
    osql, oparams = order_sql(q.order_by)
    sql = f"select id from {schema}.work_items where {q.where_sql} {osql}"
    params = list(q.params) + oparams
    if top:
        sql += " limit %s"
        params.append(int(top))
    return [r["id"] for r in conn.execute(sql, params).fetchall()]


def get_updates(conn: Connection, schema: str, wid: int) -> list[dict]:
    return conn.execute(
        f"select u.rev, u.changed_at, u.fields, i.id::text as by_id, i.display_name, i.unique_name "
        f"from {schema}.work_item_updates u left join {schema}.identities i on i.id = u.revised_by "
        f"where u.work_item_id=%s order by u.rev", (wid,)).fetchall()


def list_comments(conn: Connection, schema: str, wid: int) -> list[dict]:
    return conn.execute(
        f"select c.id, c.text, c.created_at, i.id::text as by_id, i.display_name, i.unique_name "
        f"from {schema}.comments c left join {schema}.identities i on i.id = c.created_by "
        f"where c.work_item_id=%s order by c.created_at desc, c.id desc", (wid,)).fetchall()


def add_comment(conn: Connection, schema: str, wid: int, text: str, who: Identity,
                at: datetime | None = None) -> dict:
    row = conn.execute(f"insert into {schema}.comments (work_item_id, text, created_by, created_at) "
                       f"values (%s,%s,%s,%s) returning id, text, created_at",
                       (wid, text, who.id, at or now())).fetchone()
    return {**row, "by_id": who.id, "display_name": who.display_name, "unique_name": who.unique_name}


# ----------------------------------------------------------------------------- writes
def _apply_state_side_effects(fields: dict, old_state: str, new_state: str, who: Identity, at: datetime,
                              reason_explicit: bool) -> None:
    if old_state == new_state:
        return
    ref = who.ref()
    fields["Microsoft.VSTS.Common.StateChangeDate"] = iso(at)
    if not reason_explicit:
        fields["System.Reason"] = DEFAULT_REASON.get((old_state, new_state), f"Moved to {new_state}")
    if new_state == "Active":
        fields["Microsoft.VSTS.Common.ActivatedDate"] = iso(at)
        fields["Microsoft.VSTS.Common.ActivatedBy"] = ref
        if old_state in ("Resolved", "In QA", "QA Verified", "Closed"):
            for f in ("Microsoft.VSTS.Common.ResolvedDate", "Microsoft.VSTS.Common.ResolvedBy",
                      "Microsoft.VSTS.Common.ClosedDate", "Microsoft.VSTS.Common.ClosedBy"):
                fields.pop(f, None)
    if new_state == "Resolved":
        fields["Microsoft.VSTS.Common.ResolvedDate"] = iso(at)
        fields["Microsoft.VSTS.Common.ResolvedBy"] = ref
    if new_state == "Closed":
        fields["Microsoft.VSTS.Common.ClosedDate"] = iso(at)
        fields["Microsoft.VSTS.Common.ClosedBy"] = ref


def _normalise_value(conn: Connection, schema: str, field: str, value: Any) -> Any:
    if field in ("System.AssignedTo",):
        if value in (None, ""):
            return None
        ident = find_identity(conn, schema, str(value))
        if not ident:
            raise AdoError(400, f"TF401326: Invalid identity '{value}' for field {field}.", "RuleValidationException")
        return ident.ref()
    if field == "Microsoft.VSTS.Common.Priority":
        try:
            v = int(value)
        except (TypeError, ValueError):
            raise AdoError(400, "TF401326: Priority must be an integer 1-4.", "RuleValidationException")
        if v not in (1, 2, 3, 4):
            raise AdoError(400, "TF401326: Priority must be 1-4.", "RuleValidationException")
        return v
    return value


def apply_patch(conn: Connection, schema: str, *, wid: int | None, project: str, work_item_type: str,
                ops: list[dict], who: Identity, at: datetime | None = None, bypass_rules: bool = False
                ) -> tuple[dict, dict]:
    """Create (wid=None) or update a work item from JSON-Patch ops.

    Returns (row, delta) where delta is the {"Field": {"oldValue","newValue"}} of this revision.
    """
    at = at or now()
    if wid is None:
        current = {"rev": 0, "fields": {}, "relations": []}
    else:
        current = conn.execute(f"select id, rev, fields, relations from {schema}.work_items where id=%s for update",
                               (wid,)).fetchone()
        if not current:
            raise AdoError(404, f"TF401232: Work item {wid} does not exist, or you do not have permissions to read it.",
                           "WorkItemUnauthorizedAccessException")
    fields: dict = dict(current["fields"])
    relations: list = list(current["relations"])
    old_fields = dict(fields)
    reason_explicit = False

    for op in ops:
        kind, path = op.get("op"), op.get("path", "")
        if kind == "test":
            if path == "/rev" and int(op.get("value")) != current["rev"]:
                raise AdoError(412, f"TF26071: This work item has been changed by someone else since you opened it "
                                    f"(expected rev {op.get('value')}, current {current['rev']}).",
                               "WorkItemRevisionMismatchException")
            continue
        if path.startswith("/fields/"):
            name = path[len("/fields/"):]
            if name in READ_ONLY_FIELDS and not bypass_rules:
                raise AdoError(400, f"TF401326: Field {name} is read-only.", "RuleValidationException")
            if kind in ("add", "replace"):
                fields[name] = _normalise_value(conn, schema, name, op.get("value"))
                if name == "System.Reason":
                    reason_explicit = True
                if fields[name] is None:
                    fields.pop(name)
            elif kind == "remove":
                fields.pop(name, None)
            else:
                raise AdoError(400, f"Unsupported JSON-Patch op '{kind}'", "InvalidPatchOperationException")
        elif path.startswith("/relations"):
            if kind == "add":
                relations.append(op.get("value"))
            else:
                raise AdoError(400, "Only 'add' is supported for /relations in the mock", "InvalidPatchOperationException")
        else:
            raise AdoError(400, f"Unsupported patch path '{path}'", "InvalidPatchOperationException")

    # --- rules
    old_state = old_fields.get("System.State", "")
    new_state = fields.get("System.State") or ("New" if wid is None else old_state)
    fields["System.State"] = new_state
    if new_state not in STATES:
        raise AdoError(400, f"TF401320: '{new_state}' is not a valid state for {work_item_type}.", "RuleValidationException")
    if wid is not None and not bypass_rules and not _transition_ok(old_state, new_state):
        raise AdoError(400, f"TF401320: Rule Error for field State. Error code: Required, InvalidListValue. "
                            f"Transition '{old_state}' -> '{new_state}' is not allowed.", "RuleValidationException")
    if not fields.get("System.Title"):
        raise AdoError(400, "TF401320: Rule Error for field Title. Error code: Required.", "RuleValidationException")

    if wid is None:
        wid = conn.execute(f"select nextval('{schema}.work_item_id_seq') as id").fetchone()["id"]
        fields.update({"System.Id": wid, "System.WorkItemType": work_item_type, "System.TeamProject": project,
                       "System.CreatedDate": iso(at), "System.CreatedBy": who.ref()})
        fields.setdefault("System.AreaPath", project)
        fields.setdefault("System.IterationPath", project)
        fields.setdefault("Microsoft.VSTS.Common.Priority", 2)
        fields.setdefault("Microsoft.VSTS.Common.Severity", "3 - Medium")
        if not reason_explicit:
            fields["System.Reason"] = DEFAULT_REASON[("", "New")]
        fields["Microsoft.VSTS.Common.StateChangeDate"] = iso(at)
    else:
        _apply_state_side_effects(fields, old_state, new_state, who, at, reason_explicit)

    rev = current["rev"] + 1
    fields.update({"System.Rev": rev, "System.ChangedDate": iso(at), "System.ChangedBy": who.ref()})

    delta: dict = {}
    for k in sorted(set(old_fields) | set(fields)):
        if old_fields.get(k) != fields.get(k):
            entry = {}
            if k in old_fields:
                entry["oldValue"] = old_fields[k]
            if k in fields:
                entry["newValue"] = fields[k]
            delta[k] = entry

    if current["rev"] == 0:
        conn.execute(f"insert into {schema}.work_items (id, project, rev, fields, relations) values (%s,%s,%s,%s,%s)",
                     (wid, project, rev, Jsonb(fields), Jsonb(relations)))
    else:
        conn.execute(f"update {schema}.work_items set rev=%s, fields=%s, relations=%s where id=%s",
                     (rev, Jsonb(fields), Jsonb(relations), wid))
    conn.execute(f"insert into {schema}.work_item_updates (work_item_id, rev, revised_by, changed_at, fields) "
                 f"values (%s,%s,%s,%s,%s)", (wid, rev, who.id, at, Jsonb(delta)))
    row = {"id": wid, "project": project, "rev": rev, "fields": fields, "relations": relations}
    return row, delta


def _transition_ok(old: str, new: str) -> bool:
    return can_transition(old, new)


# ----------------------------------------------------------------------------- PATs + hooks
def identity_for_pat(conn: Connection, schema: str, token_sha256: str) -> tuple[Identity, list[str]] | None:
    row = conn.execute(f"select p.scopes, i.id::text as id, i.display_name, i.unique_name from {schema}.pats p "
                       f"join {schema}.identities i on i.id = p.identity_id where p.token_sha256=%s",
                       (token_sha256,)).fetchone()
    if not row:
        return None
    return Identity(row["id"], row["display_name"], row["unique_name"]), list(row["scopes"])


def list_subscriptions(conn: Connection, schema: str, event_type: str | None = None) -> list[dict]:
    if event_type:
        return conn.execute(f"select * from {schema}.hook_subscriptions where event_type=%s", (event_type,)).fetchall()
    return conn.execute(f"select * from {schema}.hook_subscriptions order by created_at").fetchall()


def create_subscription(conn: Connection, schema: str, event_type: str, url: str,
                        user: str | None, password: str | None) -> dict:
    return conn.execute(f"insert into {schema}.hook_subscriptions (id, event_type, url, basic_user, basic_password) "
                        f"values (%s,%s,%s,%s,%s) returning *",
                        (str(uuid.uuid4()), event_type, url, user, password)).fetchone()


def record_delivery(conn: Connection, schema: str, sub_id: str, event_type: str, wid: int, rev: int,
                    status: int | None, error: str | None, attempts: int) -> None:
    conn.execute(f"insert into {schema}.hook_deliveries (subscription_id, event_type, work_item_id, rev, "
                 f"status_code, error, attempts) values (%s,%s,%s,%s,%s,%s,%s)",
                 (sub_id, event_type, wid, rev, status, error, attempts))


def dumps(obj: Any) -> str:
    return json.dumps(obj, default=str)
