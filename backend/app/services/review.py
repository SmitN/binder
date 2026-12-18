"""Shared review-side rules: schema lookups, effective values, verification state,
document status rollup, audit snapshots and the export "final" test.

Pure functions over ORM rows wherever possible; the DB-touching helpers take the
session and firm_id explicitly like the repos do.
"""

import re
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document import Document
from app.models.enums import DocType, DocumentStatus, FlagSeverity
from app.models.field import Field
from app.models.flag import Flag
from app.schemas.doctypes import get_schema

# Re-exported: below this a field is "low confidence", counted in document summaries
# and excluded from verify-all (it must be verified individually). Fields failing a
# deterministic rule are capped at 0.5 by validation, so they always count.
from app.services.validation import LOW_CONFIDENCE_THRESHOLD as LOW_CONFIDENCE_THRESHOLD


class FieldSpecLike(Protocol):
    """The parts of app.schemas.doctypes.FieldSpec the review side reads."""

    @property
    def key(self) -> str: ...
    @property
    def label(self) -> str: ...
    @property
    def box(self) -> str | None: ...
    @property
    def kind(self) -> str: ...
    @property
    def required(self) -> bool: ...


def schema_fields(doc_type: DocType) -> list[FieldSpecLike]:
    """Ordered field specs for a doc type, or [] when it has no schema."""
    schema = get_schema(doc_type)
    return list(schema.fields) if schema is not None else []


def spec_map(doc_type: DocType) -> dict[str, FieldSpecLike]:
    return {spec.key: spec for spec in schema_fields(doc_type)}


def order_fields(fields: Iterable[Field], specs: Sequence[FieldSpecLike]) -> list[Field]:
    """Schema order first; keys the schema doesn't know go last, alphabetically."""
    position = {spec.key: index for index, spec in enumerate(specs)}
    return sorted(fields, key=lambda f: (position.get(f.field_key, len(position)), f.field_key))


def effective_value(field: Field) -> str | None:
    if field.corrected_value is not None:
        return field.corrected_value
    if field.value_normalized is not None:
        return field.value_normalized
    return field.value_raw


def is_unreadable(field: Field) -> bool:
    """Extraction stores null-unreadable fields as value_raw "" with no normalized
    value; such a field can't be verified as-is, only corrected."""
    if field.corrected_value is not None:
        return False
    value = field.value_normalized if field.value_normalized is not None else field.value_raw
    return value.strip() == ""


def is_verified(field: Field) -> bool:
    return field.verified_at is not None


def parse_decimal(value: str | None) -> Decimal | None:
    """Money/number text → Decimal, tolerating "$", "," and "(1.00)" negatives."""
    if value is None:
        return None
    text = value.strip().replace("$", "").replace(",", "")
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    if not text:
        return None
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def mark_verified(field: Field, user_id: UUID, now: datetime | None = None) -> None:
    field.verified_by = user_id
    field.verified_at = now or datetime.now(UTC)


def mark_unverified(field: Field) -> None:
    # corrected_value stays: un-verifying reopens review, it doesn't erase the
    # reviewer's correction.
    field.verified_by = None
    field.verified_at = None


def rollup_document_status(document: Document, fields: Sequence[Field]) -> None:
    """verified ⇔ every field verified; a rejected or not-yet-extracted document
    is left alone."""
    if document.status not in (DocumentStatus.EXTRACTED, DocumentStatus.VERIFIED):
        return
    all_verified = all(is_verified(field) for field in fields)
    if fields and all_verified:
        document.status = DocumentStatus.VERIFIED
    elif document.status == DocumentStatus.VERIFIED and not all_verified:
        document.status = DocumentStatus.EXTRACTED


def is_open(flag: Flag) -> bool:
    return flag.resolved_by is None


def needs_individual_review(fields: Sequence[Field], flags: Sequence[Flag]) -> list[Field]:
    """Unverified fields verify-all must not rubber-stamp: low confidence (which
    includes unreadable, stored at confidence 0) or named by an unresolved flag."""
    flagged = {field_id for flag in flags if is_open(flag) for field_id in flag.related_field_ids}
    return [
        field
        for field in fields
        if not is_verified(field)
        and (field.confidence < LOW_CONFIDENCE_THRESHOLD or str(field.id) in flagged)
    ]


def is_final(
    documents: Sequence[Document], flags: Sequence[Flag]
) -> bool:
    """An export is FINAL only when every non-rejected document is verified and no
    error flag is unresolved; anything else is a DRAFT."""
    live = [doc for doc in documents if doc.status != DocumentStatus.REJECTED]
    docs_ok = all(doc.status == DocumentStatus.VERIFIED for doc in live)
    flags_ok = not any(
        flag.severity == FlagSeverity.ERROR and is_open(flag) for flag in flags
    )
    return docs_ok and flags_ok


# --- audit snapshots (JSON-safe) ----------------------------------------------


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _str_or_none(value: UUID | None) -> str | None:
    return str(value) if value is not None else None


def field_snapshot(field: Field) -> dict[str, Any]:
    return {
        "field_key": field.field_key,
        "corrected_value": field.corrected_value,
        "verified_by": _str_or_none(field.verified_by),
        "verified_at": _iso(field.verified_at),
    }


def document_snapshot(document: Document) -> dict[str, Any]:
    return {
        "doc_type": document.doc_type.value,
        "payer_name": document.payer_name,
        "status": document.status.value,
    }


def flag_snapshot(flag: Flag) -> dict[str, Any]:
    return {
        "rule_key": flag.rule_key,
        "severity": flag.severity.value,
        "resolved_by": _str_or_none(flag.resolved_by),
        "resolution_note": flag.resolution_note,
    }


# --- validation re-run ---------------------------------------------------------


async def revalidate(session: AsyncSession, firm_id: UUID, engagement_id: UUID) -> None:
    """Re-runs the deterministic rules for the engagement so flags, confidence caps
    and expected-document status reflect the reviewer's change. Flushes only."""
    # Imported lazily: the validate job module pulls in the LLM client, which the
    # API process doesn't otherwise need at import time.
    from app.jobs.validate import revalidate_engagement

    await revalidate_engagement(session, firm_id, engagement_id)


# --- export masking ------------------------------------------------------------


_EIN_SHAPE = re.compile(r"^\s*\d{2}-\d{7}\s*$")


def should_mask(kind: str | None, value: str) -> bool:
    """SSNs are masked in exports; EINs are business identifiers and shown in full.
    A generic TIN box (1099 payer/recipient TIN) holds either: mask it unless it is
    printed in EIN form (NN-NNNNNNN), so an individual's SSN is never shown in full."""
    if kind == "ssn":
        return True
    return kind == "tin" and not _EIN_SHAPE.match(value)


def mask_value(value: str) -> str:
    digits = [ch for ch in value if ch.isdigit()]
    last4 = "".join(digits[-4:]) if len(digits) >= 4 else "****"
    return f"***-**-{last4}"
