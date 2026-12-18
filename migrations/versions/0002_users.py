"""Accounts for login.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-17
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # token_version goes up when a password changes, so tokens issued before it stop working.
    op.execute(
        """
        CREATE TABLE users (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            username text NOT NULL UNIQUE,
            password_hash text NOT NULL,
            tier text NOT NULL CHECK (tier IN ('demo', 'presenter')),
            employee_id text NOT NULL,
            token_version integer NOT NULL DEFAULT 0,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE users")
