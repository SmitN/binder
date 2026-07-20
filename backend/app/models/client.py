from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models._mixins import FirmScopedMixin


class Client(FirmScopedMixin, Base):
    __tablename__ = "clients"

    display_name: Mapped[str] = mapped_column(String, nullable=False)
    external_ref: Mapped[str | None] = mapped_column(String, nullable=True)
    ssn_last4: Mapped[str | None] = mapped_column(String(4), nullable=True)
