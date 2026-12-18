import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models._mixins import FirmScopedMixin
from app.models.enums import USER_ROLE_ENUM, UserRole


class Invite(FirmScopedMixin, Base):
    __tablename__ = "invites"
    __table_args__ = (CheckConstraint("email = lower(email)", name="ck_invites_email_lowercase"),)

    email: Mapped[str] = mapped_column(String, nullable=False)
    role: Mapped[UserRole] = mapped_column(USER_ROLE_ENUM, nullable=False)
    # sha256 hex digest of the raw invite token — the raw token is only ever
    # returned once, at creation, never persisted (same principle as password_hash).
    token_hash: Mapped[str] = mapped_column(String, nullable=False, unique=True, index=True)
    invited_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
