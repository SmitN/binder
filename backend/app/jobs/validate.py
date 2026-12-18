"""Validate stage: deterministic rules -> flags, confidence caps, expected-document
status and the engagement's move to ``review``.

Flags are upserted by key (see FlagSpec.key). A human-resolved flag is never
changed or deleted; an unresolved flag whose rule no longer fires is deleted."""

import logging
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs._runtime import run_in_session
from app.models.document import Document
from app.models.enums import (
    DocType,
    DocumentStatus,
    EngagementStatus,
    ExpectedDocumentStatus,
    PageStatus,
    UploadStatus,
)
from app.models.field import Field
from app.models.flag import Flag
from app.repos import flags as flags_repo
from app.repos.documents import list_documents_by_engagement
from app.repos.engagements import get_engagement, set_engagement_status
from app.repos.expected_documents import list_expected_documents_by_engagement
from app.repos.fields import list_fields_for_documents
from app.repos.pages import list_pages_by_engagement
from app.repos.uploads import count_uploads_in_status, get_upload, list_uploads_by_engagement
from app.schemas.doctypes import get_schema
from app.services.llm import LLMClient, get_llm
from app.services.normalize import normalize
from app.services.storage import Storage, get_storage
from app.services.validation import (
    CONFIDENCE_CAP,
    DocumentFacts,
    ExpectedFacts,
    FieldFacts,
    FlagSpec,
    PageFacts,
    validate_engagement,
)

logger = logging.getLogger(__name__)

FlagKey = tuple[str, tuple[str, ...], str]


def field_facts(field: Field, document: Document) -> FieldFacts | None:
    """Effective value: a human correction wins over the extracted value."""
    schema = get_schema(document.doc_type)
    spec = schema.get(field.field_key) if schema else None
    if spec is None:
        return None
    if field.corrected_value is not None:
        return FieldFacts(str(field.id), field.field_key, field.corrected_value,
                          normalize(spec.kind, field.corrected_value))
    return FieldFacts(str(field.id), field.field_key, field.value_raw, field.value_normalized)


def document_facts(document: Document, fields: Sequence[Field]) -> DocumentFacts:
    facts: dict[str, FieldFacts] = {}
    for field in fields:
        fact = field_facts(field, document)
        if fact is not None:
            facts.setdefault(fact.key, fact)
    return DocumentFacts(str(document.id), document.doc_type, document.tax_year_detected, facts)


def flag_key(flag: Flag) -> FlagKey:
    ids = tuple(sorted(flag.related_field_ids or []))
    return (flag.rule_key, ids, "" if ids else flag.message)


async def _upsert_flags(
    session: AsyncSession, firm_id: UUID, engagement_id: UUID, specs: Sequence[FlagSpec]
) -> None:
    existing: dict[FlagKey, Flag] = {}
    for flag in await flags_repo.list_flags_by_engagement(session, firm_id, engagement_id):
        key = flag_key(flag)
        if key in existing and flag.resolved_by is None:
            await flags_repo.delete_flag(session, firm_id, flag.id)  # duplicate row
        else:
            existing.setdefault(key, flag)
    wanted = {spec.key(): spec for spec in specs}
    for key, flag in existing.items():
        if key not in wanted and flag.resolved_by is None:
            await flags_repo.delete_flag(session, firm_id, flag.id)
    for key, spec in wanted.items():
        current = existing.get(key)
        if current is None:
            await flags_repo.create_flag(
                session, firm_id, engagement_id=engagement_id, rule_key=spec.rule_key,
                severity=spec.severity, message=spec.message,
                related_field_ids=list(spec.related_field_ids),
                document_id=UUID(spec.document_id) if spec.document_id else None,
            )
        else:
            # Back-fills flags created before document_id existed, resolved or not;
            # the link is a fact about the flag, not part of the human's resolution.
            if spec.document_id and current.document_id is None:
                current.document_id = UUID(spec.document_id)
            if current.resolved_by is None:
                current.severity = spec.severity
                current.message = spec.message


def _cap_confidence(fields: Sequence[Field], specs: Sequence[FlagSpec]) -> None:
    capped = {fid for spec in specs if spec.caps_confidence for fid in spec.related_field_ids}
    for field in fields:
        if str(field.id) in capped and field.confidence > CONFIDENCE_CAP:
            field.confidence = CONFIDENCE_CAP


async def revalidate_engagement(session: AsyncSession, firm_id: UUID, engagement_id: UUID) -> None:
    """Re-run every rule for the engagement and sync flags, confidence caps and
    expected-document status. Flushes; the caller commits. Safe to call after any
    human change (field verify/correct, doc_type change, rejection)."""
    engagement = await get_engagement(session, firm_id, engagement_id)
    if engagement is None:
        return
    documents = [d for d in await list_documents_by_engagement(session, firm_id, engagement_id)
                 if d.status != DocumentStatus.REJECTED]
    fields = await list_fields_for_documents(session, firm_id, [d.id for d in documents])
    by_document: dict[UUID, list[Field]] = {}
    for field in fields:
        by_document.setdefault(field.document_id, []).append(field)
    pages = await list_pages_by_engagement(session, firm_id, engagement_id)
    expected = await list_expected_documents_by_engagement(session, firm_id, engagement_id)
    result = validate_engagement(
        engagement.tax_year,
        [document_facts(d, by_document.get(d.id, [])) for d in documents],
        [PageFacts(str(p.id), p.doc_type, p.quality_score) for p in pages],
        [ExpectedFacts(str(e.id), e.doc_type, e.payer_name, e.status, e.source.value)
         for e in expected],
        {str(d.id): d.payer_name for d in documents},
    )
    _cap_confidence(fields, result.flags)
    await _upsert_flags(session, firm_id, engagement_id, result.flags)
    for exp in expected:
        if exp.status == ExpectedDocumentStatus.EXPECTED and str(exp.id) in \
                result.received_expected_ids:
            exp.status = ExpectedDocumentStatus.RECEIVED
        elif exp.status == ExpectedDocumentStatus.RECEIVED and str(exp.id) not in \
                result.received_expected_ids:
            exp.status = ExpectedDocumentStatus.EXPECTED
    await session.flush()


_BLOCKING_UPLOAD_STATUSES = (UploadStatus.NEEDS_PASSWORD, UploadStatus.FAILED)


async def _pipeline_finished(session: AsyncSession, firm_id: UUID, engagement_id: UUID) -> bool:
    if await count_uploads_in_status(session, firm_id, engagement_id, _BLOCKING_UPLOAD_STATUSES):
        return False
    uploads = await list_uploads_by_engagement(session, firm_id, engagement_id)
    if not uploads or any(u.status != UploadStatus.PROCESSED for u in uploads):
        return False
    pages = await list_pages_by_engagement(session, firm_id, engagement_id)
    if any(p.status in (PageStatus.PENDING, PageStatus.READY) for p in pages):
        return False
    documents = await list_documents_by_engagement(session, firm_id, engagement_id)
    assembled = {pid for d in documents for pid in d.page_ids}
    unassembled = [p for p in pages if p.status == PageStatus.CLASSIFIED
                   and p.doc_type != DocType.BLANK and str(p.id) not in assembled]
    if unassembled:
        return False
    return all(d.status != DocumentStatus.CLASSIFIED for d in documents)


async def refresh_engagement_status(
    session: AsyncSession, firm_id: UUID, engagement_id: UUID
) -> None:
    """intake/processing -> review once every upload is processed (none failed or
    awaiting a password) and every non-blank page is in an extracted document.
    Never moves a review/complete engagement. Flushes; the caller commits."""
    engagement = await get_engagement(session, firm_id, engagement_id)
    if engagement is None or engagement.status not in (EngagementStatus.INTAKE,
                                                       EngagementStatus.PROCESSING):
        return
    if await _pipeline_finished(session, firm_id, engagement_id):
        await set_engagement_status(session, firm_id, engagement_id, EngagementStatus.REVIEW)


async def run_validate(
    session: AsyncSession, firm_id: UUID, upload_id: UUID, storage: Storage, llm: LLMClient
) -> bool:
    upload = await get_upload(session, firm_id, upload_id)
    if upload is None:
        logger.warning("validate: upload not found upload_id=%s", upload_id)
        return False
    await revalidate_engagement(session, firm_id, upload.engagement_id)
    await refresh_engagement_status(session, firm_id, upload.engagement_id)
    await session.commit()
    logger.info("validate done upload_id=%s", upload_id)
    return True


def validate_job(firm_id: str, upload_id: str) -> None:
    """RQ entrypoint (last stage). Arguments are UUID strings only."""
    run_in_session(lambda s: run_validate(s, UUID(firm_id), UUID(upload_id), get_storage(),
                                          get_llm()))
