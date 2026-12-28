"""Approvals: the audit trail of delete decisions.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-28
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # No key to threads or expenses: a row outlives both. `expenses` is a copy of the records
    # as they were, because the ids point to nothing after the delete.
    op.execute(
        """
        CREATE TABLE approvals (
            thread_id text NOT NULL,
            tool_call_id text NOT NULL,
            sid uuid NOT NULL REFERENCES sandboxes (sid) ON DELETE CASCADE,
            employee_id text NOT NULL,
            decision text NOT NULL CHECK (decision IN ('approve', 'reject')),
            reason text,
            expense_ids bigint[] NOT NULL,
            expenses jsonb NOT NULL,
            decided_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (thread_id, tool_call_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX approvals_owner_decided_at ON approvals (sid, employee_id, decided_at DESC)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE approvals")
