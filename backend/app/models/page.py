import uuid

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models._mixins import FirmScopedMixin
from app.models.enums import DOC_TYPE_ENUM, DocType


class Page(FirmScopedMixin, Base):
    __tablename__ = "pages"

    upload_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("uploads.id"), nullable=False, index=True
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    s3_image_key: Mapped[str] = mapped_column(String, nullable=False)
    rotation_applied: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False, default="pending")
    doc_type: Mapped[DocType | None] = mapped_column(DOC_TYPE_ENUM, nullable=True)
    tax_year_detected: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payer_hint: Mapped[str | None] = mapped_column(String, nullable=True)
    is_continuation: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    classify_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
