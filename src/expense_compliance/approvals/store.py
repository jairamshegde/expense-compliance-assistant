"""The audit trail of delete decisions, one row per delete call.

A row records the decision, not whether the delete then worked. It keeps a copy of the expenses,
because their ids point to nothing once they are deleted. Rows outlive the conversation.
"""

import datetime as dt
from dataclasses import dataclass
from typing import Any, Protocol

from psycopg.rows import class_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool


@dataclass(frozen=True)
class Approval:
    thread_id: str
    tool_call_id: str
    decision: str  # "approve" or "reject".
    reason: str | None
    expense_ids: list[int]  # Every id the delete asked for, found or not.
    expenses: list[dict[str, Any]]  # The ones found, as they were at the decision.
    decided_at: dt.datetime  # Timezone-aware.


class ApprovalLog(Protocol):
    """The rows of one session."""

    def record(
        self,
        employee_id: str,
        thread_id: str,
        tool_call_id: str,
        decision: str,
        reason: str | None,
        expense_ids: list[int],
        expenses: list[dict[str, Any]],
    ) -> None:
        """Adds a row. A second decision for the same call changes nothing."""
        ...

    def recent(self, employee_id: str) -> list[Approval]:
        """The employee's rows, newest first."""
        ...


class PostgresApprovalLog:
    """On the sync pool: the tool node that records decisions is sync."""

    def __init__(self, pool: ConnectionPool, sid: str) -> None:
        self._pool = pool
        self._sid = sid

    def record(
        self,
        employee_id: str,
        thread_id: str,
        tool_call_id: str,
        decision: str,
        reason: str | None,
        expense_ids: list[int],
        expenses: list[dict[str, Any]],
    ) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                "INSERT INTO approvals (sid, employee_id, thread_id, tool_call_id, decision, "
                "reason, expense_ids, expenses) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (thread_id, tool_call_id) DO NOTHING",
                (
                    self._sid,
                    employee_id,
                    thread_id,
                    tool_call_id,
                    decision,
                    reason,
                    expense_ids,
                    Jsonb(expenses),
                ),
            )

    def recent(self, employee_id: str) -> list[Approval]:
        with self._pool.connection() as conn, conn.cursor(row_factory=class_row(Approval)) as cur:
            cur.execute(
                "SELECT thread_id, tool_call_id, decision, reason, expense_ids, expenses, "
                "decided_at FROM approvals "
                "WHERE sid = %s AND employee_id = %s ORDER BY decided_at DESC",
                (self._sid, employee_id),
            )
            return cur.fetchall()
