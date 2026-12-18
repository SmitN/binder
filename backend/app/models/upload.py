import datetime as dt
import uuid

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models._mixins import FirmScopedMixin
from app.models.enums import UPLOAD_STATUS_ENUM, UPLOADED_BY_ENUM, UploadedBy, UploadStatus


class Upload(FirmScopedMixin, Base):
    __tablename__ = "uploads"

    engagement_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("engagements.id"), nullable=False, index=True
    )
    uploaded_by: Mapped[UploadedBy] = mapped_column(UPLOADED_BY_ENUM, nullable=False)
    original_filename: Mapped[str] = mapped_column(String, nullable=False)
    s3_key: Mapped[str] = mapped_column(String, nullable=False)
    mime: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[UploadStatus] = mapped_column(
        UPLOAD_STATUS_ENUM, nullable=False, default=UploadStatus.RECEIVED
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
