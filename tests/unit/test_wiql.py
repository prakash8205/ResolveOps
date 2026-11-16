"""WIQL subset parser -> SQL (pure, no database)."""
from __future__ import annotations

from datetime import date

import pytest

from devops_mock.wiql import WiqlError, parse_wiql

Q = "SELECT [System.Id] FROM WorkItems WHERE "


def test_basic_and_params_are_bound_not_inlined():
    q = parse_wiql(Q + "[System.State] = 'Active' AND [System.Title] CONTAINS 'x''; drop table'", project="Alpha")
    assert "drop table" not in q.where_sql                 # values never reach the SQL text
    assert "x'; drop table" in q.params[-1]


def test_macros_today_project_me():
    q = parse_wiql(Q + "[System.TeamProject] = @project AND [System.ChangedDate] >= @Today - 7 "
                       "AND [System.AssignedTo] = @Me", project="Beta", me="a@b.example", today=date(2026, 11, 13))
    assert "Beta" in q.params and "2026-11-06" in q.params and "a@b.example" in q.params


def test_in_under_order():
    q = parse_wiql(Q + "[System.State] IN ('New', 'Active') AND [System.AreaPath] UNDER 'Alpha\\Ledger' "
                       "ORDER BY [Microsoft.VSTS.Common.Priority] ASC, [System.ChangedDate] DESC", project="Alpha")
    assert q.order_by == [("Microsoft.VSTS.Common.Priority", "ASC"), ("System.ChangedDate", "DESC")]
    assert "Alpha\\Ledger\\%" in q.params and "escape ''" in q.where_sql


def test_time_precision_changes_date_comparison():
    day = parse_wiql(Q + "[System.ChangedDate] > '2026-11-01T10:00:00Z'", project="A")
    exact = parse_wiql(Q + "[System.ChangedDate] > '2026-11-01T10:00:00Z'", project="A", time_precision=True)
    assert "::date" in day.where_sql and "::date" not in exact.where_sql


@pytest.mark.parametrize("bad", [
    Q + "[System.State] = 'New' OR [System.State] = 'Active'",
    Q + "([System.State] = 'New')",
    "SELECT [System.Id] FROM WorkItemLinks",
    Q + "[System;Drop] = 'x'",
    Q + "[System.State] EVER 'New'",
])
def test_unsupported_syntax_raises(bad):
    with pytest.raises(WiqlError):
        parse_wiql(bad, project="Alpha")
