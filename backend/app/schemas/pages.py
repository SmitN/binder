from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.models.enums import DocType


class PageUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc_type: DocType | None = None
    # Absolute clockwise rotation relative to the page as rendered from the source,
    # not a delta: PATCH with 90 twice leaves the page at 90.
    rotation: Literal[0, 90, 180, 270] | None = None


class PageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    upload_id: UUID
    page_number: int
    status: str
    doc_type: DocType | None
    tax_year_detected: int | None
    payer_hint: str | None
    is_continuation: bool
    classify_confidence: float | None
    quality_score: float | None
    rotation_applied: int
