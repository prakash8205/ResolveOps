"""NotificationSender implementations.

preview : writes the message (JSON + HTML) to data/outbox/ - nothing leaves the machine. DEFAULT.
smtp    : stub. Real e-mail is out of scope for the capstone (no real e-mails rule); the class documents
          exactly what a production version must enforce before it may send.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from resolveops.errors import ErrorCode, ResolveOpsError
from resolveops.integrations.base import DeliveryResult, Notification


class PreviewNotificationSender:
    def __init__(self, outbox: Path) -> None:
        self.outbox = Path(outbox)

    def send(self, message: Notification) -> DeliveryResult:
        if not message.approval_id:
            raise ResolveOpsError("Notifications need an approval id (report preview must be approved)",
                                  code=ErrorCode.APPROVAL_REQUIRED)
        self.outbox.mkdir(parents=True, exist_ok=True)
        delivery_id = str(uuid.uuid4())
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path = self.outbox / f"{stamp}_{delivery_id[:8]}.json"
        path.write_text(json.dumps({"delivery_id": delivery_id, "status": "previewed", "to": message.to,
                                    "subject": message.subject, "body_text": message.body_text,
                                    "body_html": message.body_html, "approval_id": message.approval_id,
                                    "created_at": stamp}, indent=2))
        return DeliveryResult(status="previewed", delivery_id=delivery_id, location=str(path))


class SmtpNotificationSender:
    """Stub. A real implementation must: (1) require an approval id, (2) send only to an approved
    recipient allowlist, (3) use an idempotency key per (snapshot, recipient group), (4) record a
    delivery audit row, (5) use STARTTLS and credentials from a secret store."""

    def __init__(self, *_args, **_kwargs) -> None:
        raise ResolveOpsError("MAIL_MODE=smtp is not enabled in this capstone - use MAIL_MODE=preview",
                              code=ErrorCode.NOT_CONFIGURED)
