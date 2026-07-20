import uuid

from sqlalchemy import ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models._mixins import FirmScopedMixin
from app.models.enums import (
    DOC_TYPE_ENUM,
    EXPECTED_DOCUMENT_SOURCE_ENUM,
    EXPECTED_DOCUMENT_STATUS_ENUM,
    DocType,
    ExpectedDocumentSource,
    ExpectedDocumentStatus,
)


class ExpectedDocument(FirmScopedMixin, Base):
    __tablename__ = "expected_documents"

    engagement_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("engagements.id"), nullable=False, index=True
    )
    doc_type: Mapped[DocType] = mapped_column(DOC_TYPE_ENUM, nullable=False)
    payer_name: Mapped[str | None] = mapped_column(String, nullable=True)
    source: Mapped[ExpectedDocumentSource] = mapped_column(
        EXPECTED_DOCUMENT_SOURCE_ENUM, nullable=False
    )
    status: Mapped[ExpectedDocumentStatus] = mapped_column(
        EXPECTED_DOCUMENT_STATUS_ENUM, nullable=False, default=ExpectedDocumentStatus.EXPECTED
    )
