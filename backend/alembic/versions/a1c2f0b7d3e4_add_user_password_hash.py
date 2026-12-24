"""add users.password_hash for login

Revision ID: a1c2f0b7d3e4
Revises: f4566dfd7331
Create Date: 2026-12-23 16:45:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1c2f0b7d3e4"
down_revision: str | None = "f4566dfd7331"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add a nullable password hash; accounts without one cannot log in."""
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("password_hash", sa.String(length=255), nullable=True)
        )


def downgrade() -> None:
    """Remove the password hash column."""
    # Not as a batch: that would replace the table, and tickets refer to it.
    op.drop_column("users", "password_hash")
