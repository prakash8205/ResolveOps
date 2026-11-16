"""Adapter interfaces to external systems (like C# interfaces + DI registrations).

Agents, API and reports depend ONLY on these Protocols; config picks the implementation:
    WorkItemSource      ADO_MODE  = mock | real     (same ADO REST client, different base URL + PAT)
    CodeRepoSource      GIT_MODE  = mock | git
    LogSource           LOG_MODE  = mock | azure_monitor
    NotificationSender  MAIL_MODE = preview | smtp
    IdentityProvider    AUTH_MODE = local | entra
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, runtime_checkable


# ----------------------------------------------------------------------------- normalised data
@dataclass
class WorkItem:
    """System-neutral view of an ADO work item (agents never see raw ADO JSON)."""
    id: int
    project: str
    rev: int
    title: str
    state: str
    work_item_type: str
    area_path: str
    priority: int | None
    severity: str | None
    assigned_to: str | None            # uniqueName
    created_at: datetime
    changed_at: datetime
    tags: list[str]
    description_html: str = ""
    repro_steps_html: str = ""
    system_info: str = ""
    found_in: str | None = None
    fixed_in: str | None = None
    environment: str | None = None
    blocked: bool = False
    resolved_at: datetime | None = None
    closed_at: datetime | None = None
    attachments: list[dict] = field(default_factory=list)
    url: str = ""
    raw_fields: dict[str, Any] = field(default_factory=dict)


@dataclass
class FieldChange:
    field: str
    old: Any
    new: Any


@dataclass
class WorkItemUpdate:
    """One revision: who changed what, when (event time = System.ChangedDate, NOT revisedDate)."""
    work_item_id: int
    rev: int
    changed_at: datetime
    actor: str | None
    changes: list[FieldChange]


@dataclass
class Comment:
    id: int
    work_item_id: int
    text: str
    author: str | None
    created_at: datetime


@dataclass
class CodeFile:
    path: str
    content: str
    component: str | None = None


@dataclass
class LogLine:
    timestamp: str
    level: str
    message: str
    source: str


@dataclass
class Notification:
    to: list[str]
    subject: str
    body_text: str
    body_html: str | None = None
    approval_id: str | None = None


@dataclass
class DeliveryResult:
    status: str                  # previewed | sent | blocked
    delivery_id: str
    location: str | None = None


@dataclass
class AuthenticatedUser:
    username: str
    display_name: str
    roles: list[str]
    projects: list[str]
    email: str | None = None


# ----------------------------------------------------------------------------- interfaces
@runtime_checkable
class WorkItemSource(Protocol):
    def get_work_item(self, project: str, work_item_id: int) -> WorkItem: ...
    def get_work_items(self, project: str, ids: list[int]) -> list[WorkItem]: ...
    def query_ids(self, project: str, *, states: list[str] | None = None, area_under: str | None = None,
                  changed_since: datetime | None = None, work_item_type: str = "Bug",
                  top: int | None = None) -> list[int]: ...
    def get_updates(self, project: str, work_item_id: int) -> list[WorkItemUpdate]: ...
    def get_comments(self, project: str, work_item_id: int) -> list[Comment]: ...
    # writes: only after a human approval (approval_id is mandatory and audited)
    def add_comment(self, project: str, work_item_id: int, text: str, *, approval_id: str) -> Comment: ...
    def update_fields(self, project: str, work_item_id: int, changes: dict[str, Any], *, expected_rev: int,
                      approval_id: str) -> WorkItem: ...


@runtime_checkable
class CodeRepoSource(Protocol):
    def list_files(self, component: str | None = None) -> list[str]: ...
    def read_file(self, path: str, max_chars: int = 6000) -> CodeFile: ...
    def search(self, text: str, limit: int = 10) -> list[tuple[str, int, str]]: ...


@runtime_checkable
class LogSource(Protocol):
    def get_logs(self, project: str, work_item_id: int, max_lines: int = 200) -> list[LogLine]: ...
    def search(self, project: str, text: str, limit: int = 50) -> list[LogLine]: ...


@runtime_checkable
class NotificationSender(Protocol):
    def send(self, message: Notification) -> DeliveryResult: ...


@runtime_checkable
class IdentityProvider(Protocol):
    def authenticate(self, username: str, password: str) -> AuthenticatedUser | None: ...
    def get_user(self, username: str) -> AuthenticatedUser | None: ...
