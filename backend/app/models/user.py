from sqlalchemy import CheckConstraint, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models._mixins import FirmScopedMixin
from app.models.enums import USER_ROLE_ENUM, UserRole


class User(FirmScopedMixin, Base):
    __tablename__ = "users"
    # Emails are stored lowercase (normalized at the request-schema boundary), so
    # the plain unique index on email is effectively case-insensitive.
    __table_args__ = (CheckConstraint("email = lower(email)", name="ck_users_email_lowercase"),)

    # Globally unique (not just per-firm): login is by email+password alone, with
    # no firm identifier in the request, so email must resolve to exactly one user.
    email: Mapped[str] = mapped_column(String, nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String, nullable=False)
    role: Mapped[UserRole] = mapped_column(USER_ROLE_ENUM, nullable=False)
    # Embedded as a claim in refresh tokens only (never access tokens). Bumping
    # this invalidates every outstanding refresh token for the user at once —
    # see app/services/auth.py and the Auth section of CLAUDE.md.
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
