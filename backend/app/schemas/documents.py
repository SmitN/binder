from collections.abc import Sequence
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.document import Document as DocumentRow
from app.models.enums import DocType, DocumentStatus
from app.models.field import Field as FieldRow
from app.schemas.fields import FieldOut
from app.services.review import (
    LOW_CONFIDENCE_THRESHOLD,
    is_verified,
    order_fields,
    schema_fields,
)


class DocumentOut(BaseModel):
    id: UUID
    engagement_id: UUID
    doc_type: DocType
    payer_name: str | None
    tax_year_detected: int | None
    page_ids: list[UUID]
    status: DocumentStatus
    confidence: float | None
    field_count: int
    fields_verified: int
    low_confidence_count: int


class MissingFieldOut(BaseModel):
    """A schema field with no extracted row: blank on the form (the pipeline stores
    no row for blank boxes). Shown so the reviewer can confirm or correct it."""

    key: str
    label: str
    box: str | None
    required: bool


class DocumentDetail(DocumentOut):
    fields: list[FieldOut]
    missing_fields: list[MissingFieldOut]


class DocumentPatch(BaseModel):
    """Either ``{status: "rejected"}`` or ``{doc_type?, payer_name?}`` (at least one)."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["rejected"] | None = None
    doc_type: DocType | None = None
    payer_name: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _one_mode(self) -> Self:
        edits = self.doc_type is not None or "payer_name" in self.model_fields_set
        if self.status is not None and edits:
            raise ValueError("reject on its own; don't combine it with doc_type/payer_name")
        if self.status is None and not edits:
            raise ValueError("provide status, doc_type or payer_name")
        if self.payer_name is not None:
            self.payer_name = self.payer_name.strip() or None
        return self


def _summary(document: DocumentRow, fields: Sequence[FieldRow]) -> dict[str, Any]:
    return {
        "id": document.id,
        "engagement_id": document.engagement_id,
        "doc_type": document.doc_type,
        "payer_name": document.payer_name,
        "tax_year_detected": document.tax_year_detected,
        "page_ids": [UUID(page_id) for page_id in document.page_ids],
        "status": document.status,
        "confidence": document.confidence,
        "field_count": len(fields),
        "fields_verified": sum(1 for field in fields if is_verified(field)),
        "low_confidence_count": sum(
            1 for field in fields if field.confidence < LOW_CONFIDENCE_THRESHOLD
        ),
    }


def document_out(document: DocumentRow, fields: Sequence[FieldRow]) -> DocumentOut:
    return DocumentOut(**_summary(document, fields))


def document_detail(document: DocumentRow, fields: Sequence[FieldRow]) -> DocumentDetail:
    specs = schema_fields(document.doc_type)
    by_key = {spec.key: spec for spec in specs}
    ordered = order_fields(fields, specs)
    present = {field.field_key for field in fields}
    # Before extraction every schema field would look "missing"; that's not news.
    extracted = document.status != DocumentStatus.CLASSIFIED
    missing = [
        MissingFieldOut(key=spec.key, label=spec.label, box=spec.box, required=spec.required)
        for spec in specs
        if extracted and spec.key not in present
    ]
    return DocumentDetail(
        **_summary(document, fields),
        fields=[FieldOut.from_row(field, by_key.get(field.field_key)) for field in ordered],
        missing_fields=missing,
    )
