"""Pick adapter implementations from configuration (the 'DI container' of ResolveOps).

    from resolveops.integrations.factory import work_items
    src = work_items()                # AdoRestWorkItemSource against mock or real ADO
"""
from __future__ import annotations

from resolveops.config import Settings, get_settings
from resolveops.integrations.base import (CodeRepoSource, IdentityProvider, LogSource, NotificationSender,
                                          WorkItemSource)


def work_items(settings: Settings | None = None) -> WorkItemSource:
    from resolveops.integrations.ado_rest import AdoRestWorkItemSource
    s = settings or get_settings()
    # mock and real share one client: the mock mirrors the ADO REST contract (see devops_mock/app.py)
    return AdoRestWorkItemSource(s)


def code_repo(settings: Settings | None = None) -> CodeRepoSource:
    from resolveops.integrations.code_repo import LocalFolderCodeRepo
    s = settings or get_settings()
    return LocalFolderCodeRepo(s.integrations.git_repo_path)


def logs(settings: Settings | None = None) -> LogSource:
    from resolveops.integrations.logs import AzureMonitorLogSource, MockLogSource
    s = settings or get_settings()
    if s.integrations.log_mode == "azure_monitor":
        return AzureMonitorLogSource()
    return MockLogSource(s.integrations.log_dir)


def notifications(settings: Settings | None = None) -> NotificationSender:
    from resolveops.integrations.notifications import PreviewNotificationSender, SmtpNotificationSender
    s = settings or get_settings()
    if s.integrations.mail_mode == "smtp":
        return SmtpNotificationSender()
    return PreviewNotificationSender(s.integrations.mail_outbox_dir)


def identity(settings: Settings | None = None) -> IdentityProvider:
    from resolveops.integrations.identity import EntraIdentityProvider, LocalIdentityProvider
    s = settings or get_settings()
    if s.integrations.auth_mode == "entra":
        return EntraIdentityProvider()
    from resolveops.db import get_pool
    return LocalIdentityProvider(get_pool(s.db.database_url))
