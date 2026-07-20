import uuid

from sqlalchemy import ForeignKey, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models._mixins import FirmScopedMixin
from app.models.enums import ENGAGEMENT_STATUS_ENUM, EngagementStatus


class Engagement(FirmScopedMixin, Base):
    __tablename__ = "engagements"

    client_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("clients.id"), nullable=False, index=True
    )
    tax_year: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[EngagementStatus] = mapped_column(
        ENGAGEMENT_STATUS_ENUM, nullable=False, default=EngagementStatus.INTAKE
    )
