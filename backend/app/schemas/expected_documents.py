from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import DocType, ExpectedDocumentSource, ExpectedDocumentStatus


class ExpectedDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    engagement_id: UUID
    doc_type: DocType
    payer_name: str | None
    source: ExpectedDocumentSource
    status: ExpectedDocumentStatus


class ExpectedDocumentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc_type: DocType
    payer_name: str | None = Field(default=None, max_length=200)

    @field_validator("payer_name")
    @classmethod
    def _blank_to_none(cls, value: str | None) -> str | None:
        return (value.strip() or None) if value is not None else None


class ExpectedDocumentPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["waived", "expected"]
