"""Return the whole demo to its known, deterministic starting state.

    .venv/bin/python scripts/reset_demo_data.py

1. re-seed the mock Azure DevOps (ado_mock schema, logs, ground truth)
2. clear ResolveOps' synced copies (bugs, bug_events, sync_state, webhook_inbox) and approvals
3. full sync from the WorkItemSource (requires the mock API running on DEVOPS_MOCK_PORT)
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["DEVOPS_MOCK_HOOKS_ENABLED"] = "false"

from devops_mock.seed import Seeder  # noqa: E402
from resolveops.db import apply_schema, get_pool  # noqa: E402
from resolveops.integrations.sync import sync_all  # noqa: E402


def main() -> None:
    stats = Seeder().run()
    print("seeded:", json.dumps({k: stats[k] for k in ("work_items", "revisions", "comments")}))
    apply_schema()
    with get_pool().connection() as conn:
        conn.execute("truncate resolveops.bug_events, resolveops.bugs, resolveops.sync_state, resolveops.webhook_inbox, "
                     "resolveops.approvals")
    for r in sync_all(full=True):
        print("synced:", r)


if __name__ == "__main__":
    main()
