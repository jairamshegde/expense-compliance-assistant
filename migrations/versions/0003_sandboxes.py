"""Sandboxes: each expense belongs to the private copy of one login.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-18
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Expenses from before sandboxes belong to no one; nothing is deployed yet, so they go.
    op.execute("DELETE FROM expenses")
    # One row per login. ip_hash is keyed, so raw addresses are never stored.
    op.execute(
        """
        CREATE TABLE sandboxes (
            sid uuid PRIMARY KEY,
            user_id bigint NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            ip_hash text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "ALTER TABLE expenses ADD COLUMN sandbox_id uuid NOT NULL "
        "REFERENCES sandboxes (sid) ON DELETE CASCADE"
    )
    op.execute("DROP INDEX expenses_employee_id")
    op.execute("CREATE INDEX expenses_sandbox_employee ON expenses (sandbox_id, employee_id)")


def downgrade() -> None:
    op.execute("DROP INDEX expenses_sandbox_employee")
    op.execute("ALTER TABLE expenses DROP COLUMN sandbox_id")
    op.execute("CREATE INDEX expenses_employee_id ON expenses (employee_id)")
    op.execute("DROP TABLE sandboxes")
