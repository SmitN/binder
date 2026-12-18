"""store emails lowercase on users and invites

Revision ID: a1c3e5f7b9d2
Revises: 5fddbd362fca
Create Date: 2026-12-18 00:00:00.000000

"""
from collections.abc import Sequence

from alembic import op

revision: str = 'a1c3e5f7b9d2'
down_revision: str | None = '5fddbd362fca'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    # Normalize existing rows first. If two users differ only by email case this
    # UPDATE fails on the unique index; that's deliberate, since those accounts
    # need a human to merge or rename one, not a silent pick.
    op.execute("UPDATE users SET email = lower(email) WHERE email <> lower(email)")
    op.execute("UPDATE invites SET email = lower(email) WHERE email <> lower(email)")
    op.create_check_constraint('ck_users_email_lowercase', 'users', 'email = lower(email)')
    op.create_check_constraint('ck_invites_email_lowercase', 'invites', 'email = lower(email)')


def downgrade() -> None:
    op.drop_constraint('ck_invites_email_lowercase', 'invites', type_='check')
    op.drop_constraint('ck_users_email_lowercase', 'users', type_='check')
