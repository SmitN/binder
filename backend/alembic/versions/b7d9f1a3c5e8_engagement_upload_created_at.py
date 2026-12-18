"""created_at on engagements and uploads; one engagement per client per year

Revision ID: b7d9f1a3c5e8
Revises: a1c3e5f7b9d2
Create Date: 2026-12-18 00:00:01.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'b7d9f1a3c5e8'
down_revision: str | None = 'a1c3e5f7b9d2'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    for table in ('engagements', 'uploads'):
        op.add_column(
            table,
            sa.Column(
                'created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False
            ),
        )
    # The API's 409 for a duplicate client/year was check-then-insert; this closes the race.
    op.create_unique_constraint(
        'uq_engagements_client_year', 'engagements', ['firm_id', 'client_id', 'tax_year']
    )


def downgrade() -> None:
    op.drop_constraint('uq_engagements_client_year', 'engagements', type_='unique')
    op.drop_column('uploads', 'created_at')
    op.drop_column('engagements', 'created_at')
