"""WorkItemSource CONTRACT tests - the same suite runs against the mock now and real Azure DevOps later.

Targets
  default                     isolated mock ADO (own server on a free port, database resolveops_test)
  ADO_CONTRACT_TARGET=env     whatever .env configures (ADO_MODE / ADO_BASE_URL / ADO_ORG / ADO_PAT ...)
                              e.g. real ADO:  ADO_MODE=real ADO_BASE_URL=https://dev.azure.com ADO_ORG=<org>
Write tests (comment, field update, stale-rev conflict)
  isolated mock: always.   env target: only if ADO_ALLOW_WRITES=true and ADO_CONTRACT_SANDBOX_ITEM=<id>
  (use a throw-away work item in a sandbox project - never production).

    .venv/bin/pytest -m contract -v
    ADO_CONTRACT_TARGET=env .venv/bin/pytest -m contract -v
"""
from __future__ import annotations

import os
from datetime import timedelta

import pytest

from resolveops.errors import ErrorCode, ResolveOpsError

pytestmark = pytest.mark.contract
TARGET = os.getenv("ADO_CONTRACT_TARGET", "mock").lower()


@pytest.fixture(scope="module")
def ctx(request):
    """(source, project, other_project, sandbox_item_id or None, settings)."""
    from resolveops.config import Settings, get_settings
    from resolveops.integrations.factory import work_items

    mp = pytest.MonkeyPatch()
    if TARGET == "env":
        s = Settings()
        project = os.getenv("ADO_CONTRACT_PROJECT", s.integrations.ado_project)
        others = [p for p in s.integrations.projects if p != project]
        sandbox = os.getenv("ADO_CONTRACT_SANDBOX_ITEM")
        sandbox = int(sandbox) if sandbox and s.integrations.ado_allow_writes else None
    else:
        server = request.getfixturevalue("mock_ado_server")
        mp.setenv("ADO_MODE", "mock")
        mp.setenv("ADO_BASE_URL", server)
        mp.setenv("ADO_ALLOW_WRITES", "true")
        get_settings.cache_clear()
        s = Settings()
        project, others = "Alpha", ["Beta"]
        sandbox = work_items(s).query_ids(project, states=["New"])[0]
    yield work_items(s), project, (others[0] if others else None), sandbox, s
    mp.undo()
    get_settings.cache_clear()


@pytest.fixture(scope="module")
def some_ids(ctx):
    src, project, *_ = ctx
    ids = src.query_ids(project)
    assert ids, f"no Bugs found in project {project}"
    return ids


def test_query_returns_bug_ids(some_ids):
    assert all(isinstance(i, int) for i in some_ids)


def test_get_work_item_normalised_fields(ctx, some_ids):
    src, project, *_ = ctx
    wi = src.get_work_item(project, some_ids[0])
    assert wi.id == some_ids[0] and wi.project.lower() == project.lower()
    assert wi.work_item_type == "Bug" and wi.title and wi.state and wi.rev >= 1
    assert wi.created_at is not None and wi.changed_at is not None and wi.changed_at >= wi.created_at
    assert wi.priority is None or wi.priority in (1, 2, 3, 4)
    assert "System.Title" in wi.raw_fields                      # real ADO reference names


def test_batch_matches_single(ctx, some_ids):
    src, project, *_ = ctx
    ids = some_ids[:5]
    batch = {w.id: w for w in src.get_work_items(project, ids)}
    assert set(batch) == set(ids)
    single = src.get_work_item(project, ids[0])
    assert batch[ids[0]].rev == single.rev and batch[ids[0]].title == single.title


def test_filter_by_state(ctx, some_ids):
    src, project, *_ = ctx
    state = src.get_work_item(project, some_ids[0]).state
    ids = src.query_ids(project, states=[state])
    assert some_ids[0] in ids
    assert {w.state for w in src.get_work_items(project, ids[:50])} == {state}


def test_filter_by_area_under(ctx, some_ids):
    src, project, *_ = ctx
    area = src.get_work_item(project, some_ids[0]).area_path
    ids = src.query_ids(project, area_under=area)
    assert some_ids[0] in ids
    assert all(w.area_path == area or w.area_path.startswith(area + "\\")
               for w in src.get_work_items(project, ids[:50]))


def test_filter_by_changed_date(ctx, some_ids):
    src, project, *_ = ctx
    items = src.get_work_items(project, some_ids[:200])
    newest = max(w.changed_at for w in items)
    since = newest - timedelta(days=2)
    ids = src.query_ids(project, changed_since=since)
    assert ids and all(w.changed_at >= since for w in src.get_work_items(project, ids[:200]))


def test_updates_history_shape(ctx, some_ids):
    src, project, *_ = ctx
    wi = src.get_work_item(project, some_ids[0])
    ups = src.get_updates(project, wi.id)
    assert [u.rev for u in ups] == list(range(1, len(ups) + 1)) and ups[-1].rev == wi.rev
    assert all(u.changed_at is not None for u in ups)          # never the 9999-01-01 revisedDate sentinel
    assert [u.changed_at for u in ups] == sorted(u.changed_at for u in ups)
    assert ups[-1].changed_at == wi.changed_at
    first_state = [c for c in ups[0].changes if c.field == "System.State"]
    assert first_state and first_state[0].old is None and first_state[0].new


def test_comments_shape(ctx, some_ids):
    src, project, *_ = ctx
    for wid in some_ids[:10]:
        comments = src.get_comments(project, wid)
        if comments:
            assert all(c.work_item_id == wid and c.text and c.created_at for c in comments)
            return
    pytest.skip("no comments on the first 10 items")


def test_unknown_item_is_not_found(ctx):
    src, project, *_ = ctx
    with pytest.raises(ResolveOpsError) as ei:
        src.get_work_item(project, 99_999_999)
    assert ei.value.code == ErrorCode.NOT_FOUND


def test_cross_project_item_is_not_returned(ctx):
    src, project, other, *_ = ctx
    if not other:
        pytest.skip("only one project configured")
    other_id = src.query_ids(other)[0]
    with pytest.raises(ResolveOpsError) as ei:
        src.get_work_item(project, other_id)                   # ADO ids are org-wide: adapter must scope
    assert ei.value.code == ErrorCode.NOT_FOUND
    assert all(w.project == project for w in src.get_work_items(project, [other_id]))


def test_bad_pat_is_unauthorized(ctx, monkeypatch):
    *_, s = ctx
    from resolveops.config import Settings
    from resolveops.integrations.ado_rest import AdoRestWorkItemSource
    monkeypatch.setenv("ADO_PAT", "definitely-not-a-valid-pat")
    with pytest.raises(ResolveOpsError) as ei:
        AdoRestWorkItemSource(Settings()).query_ids(ctx[1])
    assert ei.value.code == ErrorCode.UNAUTHORIZED


# ----------------------------------------------------------------------------- writes
@pytest.fixture
def sandbox(ctx):
    src, project, _o, item, _s = ctx
    if item is None:
        pytest.skip("write tests need ADO_ALLOW_WRITES=true and ADO_CONTRACT_SANDBOX_ITEM")
    return src, project, item


def test_update_fields_with_approval_and_conflict(sandbox):
    src, project, wid = sandbox
    before = src.get_work_item(project, wid)
    tag = "resolveops-contract"
    tags = "; ".join(sorted(set(before.tags) | {tag}))
    after = src.update_fields(project, wid, {"System.Tags": tags}, expected_rev=before.rev, approval_id="APR-TEST")
    assert after.rev == before.rev + 1 and tag in after.tags
    with pytest.raises(ResolveOpsError) as ei:                 # stale revision -> optimistic concurrency
        src.update_fields(project, wid, {"System.Tags": tags}, expected_rev=before.rev, approval_id="APR-TEST")
    assert ei.value.code == ErrorCode.CONFLICT
    restored = src.update_fields(project, wid, {"System.Tags": "; ".join(before.tags)}, expected_rev=after.rev,
                                 approval_id="APR-TEST")
    assert tag not in restored.tags


def test_add_comment_with_approval(sandbox):
    src, project, wid = sandbox
    c = src.add_comment(project, wid, "ResolveOps contract test comment", approval_id="APR-TEST")
    assert c.id and c.work_item_id == wid
    assert any(x.id == c.id for x in src.get_comments(project, wid))


def test_read_only_pat_cannot_write(ctx, monkeypatch):
    if TARGET == "env":
        pytest.skip("mock-only: needs DEVOPS_MOCK_READONLY_PAT")
    src, project, _o, wid, _s = ctx
    from resolveops.config import Settings
    from resolveops.integrations.ado_rest import AdoRestWorkItemSource
    monkeypatch.setenv("ADO_PAT", os.environ["DEVOPS_MOCK_READONLY_PAT"])
    ro = AdoRestWorkItemSource(Settings())
    rev = ro.get_work_item(project, wid).rev                   # reads work
    with pytest.raises(ResolveOpsError) as ei:
        ro.update_fields(project, wid, {"System.Tags": "x"}, expected_rev=rev, approval_id="APR-TEST")
    assert ei.value.code == ErrorCode.UNAUTHORIZED
