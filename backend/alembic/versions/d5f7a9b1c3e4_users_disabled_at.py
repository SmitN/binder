"""users.disabled_at: admin deactivation

Revision ID: d5f7a9b1c3e4
Revises: c3e5a7b9d1f2
Create Date: 2026-12-18 00:00:03.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'd5f7a9b1c3e4'
down_revision: str | None = 'c3e5a7b9d1f2'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('users', sa.Column('disabled_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'disabled_at')
