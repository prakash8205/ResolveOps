"""Adapters that need no network: code repo, logs, notifications, identity, state mapping, write guards."""
from __future__ import annotations

import pytest

from resolveops.errors import ErrorCode, ResolveOpsError
from resolveops.integrations.base import Notification
from resolveops.integrations.code_repo import LocalFolderCodeRepo
from resolveops.integrations.identity import hash_password, verify_password
from resolveops.integrations.logs import MockLogSource
from resolveops.integrations.notifications import PreviewNotificationSender
from resolveops.integrations.state_mapping import canonical, category, is_reopen
from tests.conftest import ROOT


def test_code_repo_reads_and_blocks_traversal():
    repo = LocalFolderCodeRepo(ROOT / "data" / "mock_repo")
    assert "payments-gateway/db-config.yaml" in repo.list_files()
    assert "maxPoolSize: 10" in repo.read_file("payments-gateway/db-config.yaml").content
    assert repo.search("Idempotency")[0][0] == "checkout/OrdersController.cs"
    with pytest.raises(ResolveOpsError) as ei:
        repo.read_file("../../.env")
    assert ei.value.code == ErrorCode.FORBIDDEN


def test_logs_are_redacted(tmp_path):
    (tmp_path / "Alpha").mkdir()
    (tmp_path / "Alpha" / "7.log").write_text(
        "2026-11-01T10:00:00.000Z WARN  [payments] slow response user=jane@corp.example token=abcd1234efgh\n"
        "garbage line\n")
    lines = MockLogSource(tmp_path).get_logs("Alpha", 7)
    assert len(lines) == 1 and "jane@corp.example" not in lines[0].message
    assert "[REDACTED:EMAIL]" in lines[0].message and "abcd1234efgh" not in lines[0].message
    with pytest.raises(ResolveOpsError):
        MockLogSource(tmp_path).get_logs("../etc", 1)


def test_preview_sender_requires_approval(tmp_path):
    sender = PreviewNotificationSender(tmp_path)
    with pytest.raises(ResolveOpsError) as ei:
        sender.send(Notification(to=["pm@x.example"], subject="s", body_text="b"))
    assert ei.value.code == ErrorCode.APPROVAL_REQUIRED
    res = sender.send(Notification(to=["pm@x.example"], subject="s", body_text="b", approval_id="APR-1"))
    assert res.status == "previewed" and (tmp_path / res.location.split("/")[-1]).exists()


def test_password_hashing():
    h = hash_password("Demo-Pass-123")
    assert h.startswith("$2b$") and verify_password("Demo-Pass-123", h) and not verify_password("wrong", h)


def test_state_mapping_and_reopen():
    assert canonical("Active") == "In Progress" and canonical("Resolved") == "Fixed"
    assert category("In QA") == "resolved" and category("Closed") == "closed"
    assert is_reopen("Closed", "Active") and is_reopen("In QA", "Active")
    assert not is_reopen("New", "Active")


def test_ado_writes_require_flag_and_approval(fake_settings, monkeypatch):
    from resolveops.integrations.ado_rest import AdoRestWorkItemSource
    monkeypatch.setenv("ADO_PAT", "x")
    monkeypatch.setenv("ADO_ALLOW_WRITES", "false")              # explicit: .env may enable approved writes
    from resolveops.config import Settings
    src = AdoRestWorkItemSource(Settings())
    with pytest.raises(ResolveOpsError) as ei:
        src.update_fields("Alpha", 1, {"System.State": "Active"}, expected_rev=1, approval_id="APR-1")
    assert ei.value.code == ErrorCode.APPROVAL_REQUIRED          # writes switched off
    monkeypatch.setenv("ADO_ALLOW_WRITES", "true")
    src = AdoRestWorkItemSource(Settings())
    with pytest.raises(ResolveOpsError) as ei:
        src.update_fields("Alpha", 1, {"System.State": "Active"}, expected_rev=1, approval_id="")
    assert ei.value.code == ErrorCode.APPROVAL_REQUIRED
    with pytest.raises(ResolveOpsError) as ei:
        src.update_fields("Alpha", 1, {"System.CreatedBy": "x"}, expected_rev=1, approval_id="APR-1")
    assert ei.value.code == ErrorCode.FORBIDDEN
