import uuid

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models._mixins import FirmScopedMixin
from app.models.enums import FLAG_SEVERITY_ENUM, FlagSeverity


class Flag(FirmScopedMixin, Base):
    __tablename__ = "flags"

    engagement_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("engagements.id"), nullable=False, index=True
    )
    rule_key: Mapped[str] = mapped_column(String, nullable=False)
    severity: Mapped[FlagSeverity] = mapped_column(FLAG_SEVERITY_ENUM, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    related_field_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    # The document the flag is about; null for engagement-wide flags (duplicates,
    # expected documents, page quality). Cleared if the document is deleted.
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True,
        index=True,
    )
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
