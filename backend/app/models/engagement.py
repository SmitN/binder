import datetime as dt
import uuid

from sqlalchemy import DateTime, ForeignKey, Integer, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models._mixins import FirmScopedMixin
from app.models.enums import ENGAGEMENT_STATUS_ENUM, EngagementStatus


class Engagement(FirmScopedMixin, Base):
    __tablename__ = "engagements"
    __table_args__ = (
        UniqueConstraint("firm_id", "client_id", "tax_year", name="uq_engagements_client_year"),
    )

    client_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("clients.id"), nullable=False, index=True
    )
    tax_year: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[EngagementStatus] = mapped_column(
        ENGAGEMENT_STATUS_ENUM, nullable=False, default=EngagementStatus.INTAKE
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
