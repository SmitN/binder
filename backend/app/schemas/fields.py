from datetime import datetime
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.field import Field as FieldRow
from app.services.review import FieldSpecLike, effective_value


class FieldOut(BaseModel):
    id: UUID
    document_id: UUID
    field_key: str
    label: str
    kind: str | None
    box: str | None
    value_raw: str
    value_normalized: str | None
    confidence: float
    source_page_id: UUID
    bbox_norm: dict[str, Any] | None
    verified_by: UUID | None
    verified_at: datetime | None
    corrected_value: str | None
    effective_value: str | None

    @classmethod
    def from_row(cls, field: FieldRow, spec: FieldSpecLike | None) -> "FieldOut":
        return cls(
            id=field.id,
            document_id=field.document_id,
            field_key=field.field_key,
            label=spec.label if spec is not None else field.field_key,
            kind=spec.kind if spec is not None else None,
            box=spec.box if spec is not None else None,
            value_raw=field.value_raw,
            value_normalized=field.value_normalized,
            confidence=field.confidence,
            source_page_id=field.source_page_id,
            bbox_norm=field.bbox_norm,
            verified_by=field.verified_by,
            verified_at=field.verified_at,
            corrected_value=field.corrected_value,
            effective_value=effective_value(field),
        )


class FieldPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["verify", "correct", "unverify"]
    corrected_value: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _corrected_value_only_with_correct(self) -> Self:
        if self.action == "correct":
            # "" is a valid correction: the reviewer confirms the box is blank.
            if self.corrected_value is None:
                raise ValueError("corrected_value is required for action 'correct'")
            self.corrected_value = self.corrected_value.strip()
        elif self.corrected_value is not None:
            raise ValueError("corrected_value is only allowed with action 'correct'")
        return self
