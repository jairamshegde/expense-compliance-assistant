"""The approvals table: one row per decision, private to a session and employee."""

import psycopg
import pytest
from psycopg_pool import ConnectionPool

from expense_compliance.approvals.store import PostgresApprovalLog
from tests.conftest import make_sandbox

pytestmark = pytest.mark.db
COFFEE = {"id": 7, "amount": 4.0, "description": "coffee", "date": "2026-11-02"}


def test_the_first_decision_for_a_call_is_kept(db_url: str) -> None:
    sid = make_sandbox(db_url)
    with ConnectionPool(db_url, min_size=1, max_size=1) as pool:
        log = PostgresApprovalLog(pool, sid)
        log.record("E1001", "t1", "c1", "approve", None, [7, 9], [COFFEE])
        log.record("E1001", "t1", "c1", "reject", "Changed my mind", [7, 9], [])

        [row] = log.recent("E1001")

    assert (row.thread_id, row.tool_call_id, row.decision, row.reason) == (
        "t1",
        "c1",
        "approve",
        None,
    )
    assert (row.expense_ids, row.expenses) == ([7, 9], [COFFEE])
    assert row.decided_at.tzinfo is not None


def test_rows_are_newest_first_and_private(db_url: str) -> None:
    mine, other = make_sandbox(db_url), make_sandbox(db_url)
    with ConnectionPool(db_url, min_size=1, max_size=1) as pool:
        log = PostgresApprovalLog(pool, mine)
        log.record("E1001", "t1", "c1", "approve", None, [1], [])
        log.record("E1001", "t2", "c1", "reject", "No", [2], [])
        log.record("E1002", "t3", "c1", "approve", None, [3], [])
        PostgresApprovalLog(pool, other).record("E1001", "t4", "c1", "approve", None, [4], [])

        assert [r.thread_id for r in log.recent("E1001")] == ["t2", "t1"]


def test_rows_outlive_the_conversation(db_url: str) -> None:
    sid = make_sandbox(db_url)
    with ConnectionPool(db_url, min_size=1, max_size=1) as pool:
        log = PostgresApprovalLog(pool, sid)
        with psycopg.connect(db_url, autocommit=True) as conn:
            conn.execute(
                "INSERT INTO threads (thread_id, title, sid, employee_id) "
                "VALUES ('t1', 'x', %s, 'E1001')",
                (sid,),
            )
            log.record("E1001", "t1", "c1", "approve", None, [1], [])
            conn.execute("DELETE FROM threads")

        assert len(log.recent("E1001")) == 1
