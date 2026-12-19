"""The model each conversation runs on: the tier's primary model or the presenter's fallback.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-19
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing conversations ran on the primary model.
    op.execute(
        "ALTER TABLE threads ADD COLUMN provider text NOT NULL DEFAULT 'primary' "
        "CHECK (provider IN ('primary', 'fallback'))"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE threads DROP COLUMN provider")
