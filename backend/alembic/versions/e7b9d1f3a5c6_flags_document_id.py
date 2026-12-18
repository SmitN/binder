"""flags.document_id: the document a flag is about

Revision ID: e7b9d1f3a5c6
Revises: d5f7a9b1c3e4
Create Date: 2026-12-18 00:00:04.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'e7b9d1f3a5c6'
down_revision: str | None = 'd5f7a9b1c3e4'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('flags', sa.Column('document_id', sa.UUID(), nullable=True))
    op.create_foreign_key(
        'flags_document_id_fkey', 'flags', 'documents', ['document_id'], ['id'],
        ondelete='SET NULL',
    )
    op.create_index(op.f('ix_flags_document_id'), 'flags', ['document_id'])
    # Back-fill from the related fields where they all sit on one document of the
    # same firm. Engagement-wide and document-level flags without fields are linked
    # by the next validation run.
    op.execute(
        """
        UPDATE flags f
        SET document_id = sub.document_id
        FROM (
            SELECT fl.id AS flag_id, MIN(fd.document_id::text)::uuid AS document_id
            FROM flags fl
            CROSS JOIN LATERAL jsonb_array_elements_text(fl.related_field_ids) AS rel(field_id)
            JOIN fields fd ON fd.id::text = rel.field_id AND fd.firm_id = fl.firm_id
            GROUP BY fl.id
            HAVING COUNT(DISTINCT fd.document_id) = 1
        ) sub
        WHERE f.id = sub.flag_id
        """
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_flags_document_id'), table_name='flags')
    op.drop_constraint('flags_document_id_fkey', 'flags', type_='foreignkey')
    op.drop_column('flags', 'document_id')
