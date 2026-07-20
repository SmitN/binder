import uuid

from sqlalchemy import Float, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models._mixins import FirmScopedMixin
from app.models.enums import DOC_TYPE_ENUM, DOCUMENT_STATUS_ENUM, DocType, DocumentStatus


class Document(FirmScopedMixin, Base):
    __tablename__ = "documents"

    engagement_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("engagements.id"), nullable=False, index=True
    )
    doc_type: Mapped[DocType] = mapped_column(DOC_TYPE_ENUM, nullable=False)
    payer_name: Mapped[str | None] = mapped_column(String, nullable=True)
    tax_year_detected: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[DocumentStatus] = mapped_column(
        DOCUMENT_STATUS_ENUM, nullable=False, default=DocumentStatus.CLASSIFIED
    )
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
