from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.models.enums import EngagementStatus


class EngagementCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Range (2000..current year + 1) is checked in the route: it moves with the clock.
    tax_year: int


class EngagementUpdate(BaseModel):
    """The only manual transitions: review -> complete (any role, once everything is
    verified) and complete -> review (admin only). The rest is system-driven."""

    model_config = ConfigDict(extra="forbid")

    status: Literal[EngagementStatus.REVIEW, EngagementStatus.COMPLETE]


class EngagementOut(BaseModel):
    id: UUID
    client_id: UUID
    client_display_name: str
    tax_year: int
    status: EngagementStatus


class EngagementCountsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uploads: int
    # needs_password or failed: these hold the engagement in `processing`.
    uploads_needing_attention: int
    pages: int
    documents: int
    documents_verified: int
    fields: int
    fields_verified: int
    open_flags: int
    open_error_flags: int
    expected_missing: int


class EngagementDetail(EngagementOut):
    counts: EngagementCountsOut
