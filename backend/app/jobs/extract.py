"""Extract stage: per document, LLM + doc-type schema -> draft field rows.

Field rows are stored for status "present" (value_raw exactly as printed) and
"unreadable" (value_raw "", confidence 0) so the reviewer sees the gap; "blank"
boxes get no row. Only documents still in status ``classified`` are extracted, so a
re-run never touches documents a human has worked on."""

import logging
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs import pipeline
from app.jobs._pages import load_page
from app.jobs._runtime import run_in_session
from app.models.document import Document
from app.models.enums import DocumentStatus
from app.models.field import Field
from app.models.page import Page
from app.repos import documents as documents_repo
from app.repos import fields as fields_repo
from app.repos.pages import get_page, list_pages_by_upload
from app.repos.uploads import get_upload
from app.schemas.doctypes import DocTypeSchema, FieldSpec, get_schema
from app.services.llm import (
    ExtractedField,
    ExtractionResult,
    LLMClient,
    LLMError,
    get_llm,
    unreadable_result,
)
from app.services.normalize import normalize
from app.services.storage import Storage, get_storage

logger = logging.getLogger(__name__)


def _human_touched(field: Field) -> bool:
    return field.verified_by is not None or field.corrected_value is not None


async def _clear_machine_fields(
    session: AsyncSession, firm_id: UUID, document: Document
) -> set[str]:
    """Drop leftover machine drafts (an interrupted earlier run); keep and return the
    keys of fields a human verified or corrected."""
    kept: set[str] = set()
    for field in await fields_repo.list_fields_by_document(session, firm_id, document.id):
        if _human_touched(field):
            kept.add(field.field_key)
        else:
            await session.delete(field)
    await session.flush()
    return kept


async def _call_llm(
    session: AsyncSession, firm_id: UUID, document: Document, schema: DocTypeSchema,
    pages: Sequence[Page], storage: Storage, llm: LLMClient,
) -> ExtractionResult:
    loaded = [load_page(storage, firm_id, document.engagement_id, page) for page in pages]
    try:
        return await llm.extract_fields(
            session, firm_id, doc_type=document.doc_type, schema=schema,
            images_png=[image for image, _ in loaded], text_layers=[text for _, text in loaded],
            engagement_id=document.engagement_id,
        )
    except LLMError as exc:
        logger.warning("extract failed document_id=%s error=%s", document.id,
                       type(exc).__name__)
        return unreadable_result(schema)


async def _store_field(
    session: AsyncSession, firm_id: UUID, document: Document, spec: FieldSpec,
    extracted: ExtractedField, pages: Sequence[Page],
) -> None:
    if extracted.status == "blank":
        return
    index = extracted.page_index
    on_known_page = index is not None and 0 <= index < len(pages)
    source = pages[index] if on_known_page and index is not None else pages[0]
    if extracted.status == "present" and extracted.value:
        raw, confidence = extracted.value, extracted.confidence
    else:
        raw, confidence = "", 0.0
    field = await fields_repo.create_field(
        session, firm_id, document_id=document.id, field_key=spec.key, value_raw=raw,
        confidence=confidence, source_page_id=source.id,
        value_normalized=normalize(spec.kind, raw) if raw else None,
    )
    # A box is only meaningful on the page it was read from; page_id is omitted
    # because it defaults to source_page_id.
    if raw and on_known_page and extracted.bbox_norm is not None:
        field.bbox_norm = dict(extracted.bbox_norm)


async def extract_document(
    session: AsyncSession, firm_id: UUID, document: Document, pages: Sequence[Page],
    storage: Storage, llm: LLMClient,
) -> None:
    """Extract one ``classified`` document whose pages are given in order."""
    schema = get_schema(document.doc_type)
    if schema is None or not pages:
        document.status = DocumentStatus.EXTRACTED
        return
    kept = await _clear_machine_fields(session, firm_id, document)
    result = await _call_llm(session, firm_id, document, schema, pages, storage, llm)
    for spec in schema.fields:
        if spec.key in kept:
            continue
        extracted = result.fields.get(spec.key) or ExtractedField(spec.key, "unreadable",
                                                                  None, 0.0)
        await _store_field(session, firm_id, document, spec, extracted, pages)
    if result.payer_name:
        document.payer_name = result.payer_name
    if result.tax_year is not None:
        document.tax_year_detected = result.tax_year
    document.status = DocumentStatus.EXTRACTED
    await session.flush()


def _pages_of(document: Document, pages_by_id: dict[str, Page]) -> list[Page]:
    return [pages_by_id[pid] for pid in document.page_ids if pid in pages_by_id]


async def run_extract(
    session: AsyncSession, firm_id: UUID, upload_id: UUID, storage: Storage, llm: LLMClient
) -> bool:
    upload = await get_upload(session, firm_id, upload_id)
    if upload is None:
        logger.warning("extract: upload not found upload_id=%s", upload_id)
        return False
    pages = await list_pages_by_upload(session, firm_id, upload_id)
    pages_by_id = {str(p.id): p for p in pages}
    documents = await documents_repo.list_documents_for_pages(
        session, firm_id, [p.id for p in pages]
    )
    pending = [d for d in documents if d.status == DocumentStatus.CLASSIFIED]
    for document in pending:
        await extract_document(session, firm_id, document, _pages_of(document, pages_by_id),
                               storage, llm)
    await session.commit()
    logger.info("extract done upload_id=%s documents=%d", upload_id, len(pending))
    return True


async def run_extract_document(
    session: AsyncSession, firm_id: UUID, document_id: UUID, storage: Storage, llm: LLMClient
) -> Document | None:
    """Re-extract one document (e.g. after a reviewer changed its doc_type and reset
    it to ``classified``). Doesn't commit."""
    document = await documents_repo.get_document(session, firm_id, document_id)
    if document is None or document.status != DocumentStatus.CLASSIFIED:
        return document
    pages = [p for pid in document.page_ids
             if (p := await get_page(session, firm_id, UUID(pid))) is not None]
    await extract_document(session, firm_id, document, pages, storage, llm)
    return document


def extract_job(firm_id: str, upload_id: str) -> None:
    """RQ entrypoint. Arguments are UUID strings only."""
    ok = run_in_session(lambda s: run_extract(s, UUID(firm_id), UUID(upload_id),
                                              get_storage(), get_llm()))
    if ok:
        pipeline.after_extract(UUID(firm_id), UUID(upload_id))


async def _extract_document_and_validate(
    session: AsyncSession, firm_id: UUID, document_id: UUID
) -> None:
    from app.jobs.validate import refresh_engagement_status, revalidate_engagement

    document = await run_extract_document(session, firm_id, document_id, get_storage(),
                                          get_llm())
    if document is not None:
        await revalidate_engagement(session, firm_id, document.engagement_id)
        await refresh_engagement_status(session, firm_id, document.engagement_id)
    await session.commit()


def extract_document_job(firm_id: str, document_id: str) -> None:
    """RQ entrypoint for re-extracting one document, then re-validating its
    engagement. Arguments are UUID strings only."""
    run_in_session(lambda s: _extract_document_and_validate(s, UUID(firm_id),
                                                            UUID(document_id)))
