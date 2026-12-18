"""llm_calls.engagement_id for LLM cost per engagement

Revision ID: c3e5a7b9d1f2
Revises: b7d9f1a3c5e8
Create Date: 2026-12-18 00:00:02.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'c3e5a7b9d1f2'
down_revision: str | None = 'b7d9f1a3c5e8'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('llm_calls', sa.Column('engagement_id', sa.UUID(), nullable=True))
    op.create_foreign_key(
        'llm_calls_engagement_id_fkey', 'llm_calls', 'engagements', ['engagement_id'], ['id']
    )
    op.create_index(op.f('ix_llm_calls_engagement_id'), 'llm_calls', ['engagement_id'])


def downgrade() -> None:
    op.drop_index(op.f('ix_llm_calls_engagement_id'), table_name='llm_calls')
    op.drop_constraint('llm_calls_engagement_id_fkey', 'llm_calls', type_='foreignkey')
    op.drop_column('llm_calls', 'engagement_id')
