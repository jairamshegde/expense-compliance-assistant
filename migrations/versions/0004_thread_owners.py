"""Thread owners: each conversation belongs to one sandbox and one employee.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-18
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Conversations from before owners existed belong to no one; nothing is deployed yet.
    op.execute("DELETE FROM threads")
    # LangGraph's tables exist only after the API has started once.
    op.execute(
        """
        DO $$ BEGIN
            IF to_regclass('checkpoints') IS NOT NULL THEN
                DELETE FROM checkpoint_writes;
                DELETE FROM checkpoint_blobs;
                DELETE FROM checkpoints;
            END IF;
        END $$
        """
    )
    op.execute(
        "ALTER TABLE threads "
        "ADD COLUMN sid uuid NOT NULL REFERENCES sandboxes (sid) ON DELETE CASCADE, "
        "ADD COLUMN employee_id text NOT NULL"
    )
    op.execute("DROP INDEX threads_updated_at")
    op.execute(
        "CREATE INDEX threads_owner_updated_at ON threads (sid, employee_id, updated_at DESC)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX threads_owner_updated_at")
    op.execute("ALTER TABLE threads DROP COLUMN sid, DROP COLUMN employee_id")
    op.execute("CREATE INDEX threads_updated_at ON threads (updated_at DESC)")
