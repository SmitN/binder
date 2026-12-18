from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import FlagSeverity


class FlagOut(BaseModel):
    id: UUID
    engagement_id: UUID
    rule_key: str
    severity: FlagSeverity
    message: str
    related_field_ids: list[UUID]
    document_id: UUID | None  # the document the flag is about; null if engagement-wide
    resolved_by: UUID | None
    resolution_note: str | None


class FlagResolve(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolution_note: str = Field(min_length=1, max_length=2000)

    @field_validator("resolution_note")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("resolution_note must not be blank")
        return value.strip()
