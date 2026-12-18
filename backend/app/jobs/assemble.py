"""Assemble stage: group an upload's classified pages into documents. Pure Python.

Re-runs keep every existing document whose exact page set is still produced (with
its fields, verifications and corrections untouched); only documents whose page
set changed are deleted and recreated. One refinement so a manual page
reclassification takes effect: a kept page set whose doc_type no longer matches
its pages is rebuilt too, unless a human has worked on that document (verified,
rejected, or any field verified/corrected), in which case human work wins."""

import logging
from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs import pipeline
from app.jobs._runtime import run_in_session
from app.models.document import Document
from app.models.enums import DocType, DocumentStatus, PageStatus
from app.models.field import Field
from app.models.page import Page
from app.repos import documents as documents_repo
from app.repos.fields import delete_fields_for_document, list_fields_for_documents
from app.repos.pages import list_pages_by_upload
from app.repos.uploads import get_upload
from app.services.llm import LLMClient, get_llm
from app.services.storage import Storage, get_storage

logger = logging.getLogger(__name__)


class PageLike(Protocol):
    @property
    def page_number(self) -> int: ...
    @property
    def doc_type(self) -> DocType | None: ...
    @property
    def is_continuation(self) -> bool: ...


def _joins(page: PageLike, group: Sequence[PageLike]) -> bool:
    previous = group[-1].doc_type
    if page.doc_type == DocType.BROKERAGE_PACKET and previous == DocType.BROKERAGE_PACKET:
        return True
    return page.is_continuation and (
        page.doc_type == previous or previous == DocType.BROKERAGE_PACKET
    )


def group_pages[P: PageLike](pages: Sequence[P]) -> list[list[P]]:
    """Consecutive pages form one document when the later page is a continuation
    of the same type (any continuation joins a brokerage packet). BLANK and
    unclassified pages are dropped; a blank page (e.g. a duplex back side) doesn't
    break a run of continuation pages."""
    groups: list[list[P]] = []
    for page in sorted(pages, key=lambda p: p.page_number):
        if page.doc_type is None or page.doc_type == DocType.BLANK:
            continue
        if groups and _joins(page, groups[-1]):
            groups[-1].append(page)
        else:
            groups.append([page])
    return groups


def _page_key(page_ids: Sequence[object]) -> tuple[str, ...]:
    return tuple(str(p) for p in page_ids)


async def _create_document(
    session: AsyncSession, firm_id: UUID, engagement_id: UUID, group: list[Page]
) -> None:
    first = group[0]
    assert first.doc_type is not None  # noqa: S101  group_pages drops unclassified pages
    document = await documents_repo.create_document(
        session, firm_id, engagement_id=engagement_id, doc_type=first.doc_type,
        page_ids=list(_page_key([p.id for p in group])), status=DocumentStatus.CLASSIFIED,
    )
    document.payer_name = first.payer_hint
    document.tax_year_detected = next(
        (p.tax_year_detected for p in group if p.tax_year_detected is not None), None
    )
    confidences = [p.classify_confidence for p in group if p.classify_confidence is not None]
    document.confidence = min(confidences) if confidences else None


def _human_touched(document: Document, fields: Sequence[Field]) -> bool:
    if document.status in (DocumentStatus.VERIFIED, DocumentStatus.REJECTED):
        return True
    return any(f.verified_by is not None or f.corrected_value is not None for f in fields)


def _keep(document: Document, group: list[Page] | None, fields: Sequence[Field]) -> bool:
    if group is None:
        return False
    return group[0].doc_type == document.doc_type or _human_touched(document, fields)


async def run_assemble(
    session: AsyncSession, firm_id: UUID, upload_id: UUID, storage: Storage, llm: LLMClient
) -> bool:
    upload = await get_upload(session, firm_id, upload_id)
    if upload is None:
        logger.warning("assemble: upload not found upload_id=%s", upload_id)
        return False
    all_pages = await list_pages_by_upload(session, firm_id, upload_id)
    pages = [p for p in all_pages if p.status == PageStatus.CLASSIFIED]
    wanted = {_page_key([p.id for p in g]): g for g in group_pages(pages)}
    all_page_ids = [p.id for p in all_pages]
    existing = await documents_repo.list_documents_for_pages(session, firm_id, all_page_ids)
    fields_by_doc: dict[UUID, list[Field]] = {}
    for field in await list_fields_for_documents(session, firm_id, [d.id for d in existing]):
        fields_by_doc.setdefault(field.document_id, []).append(field)
    kept: set[tuple[str, ...]] = set()
    for document in existing:
        key = _page_key(document.page_ids)
        if key not in kept and _keep(document, wanted.get(key), fields_by_doc.get(document.id, [])):
            kept.add(key)
            continue
        await delete_fields_for_document(session, firm_id, document.id)
        await documents_repo.delete_document(session, firm_id, document.id)
    for key, group in wanted.items():
        if key not in kept:
            await _create_document(session, firm_id, upload.engagement_id, group)
    await session.commit()
    logger.info("assemble done upload_id=%s documents=%d kept=%d", upload_id, len(wanted),
                len(kept))
    return True


def assemble_job(firm_id: str, upload_id: str) -> None:
    """RQ entrypoint. Arguments are UUID strings only."""
    ok = run_in_session(lambda s: run_assemble(s, UUID(firm_id), UUID(upload_id),
                                               get_storage(), get_llm()))
    if ok:
        pipeline.after_assemble(UUID(firm_id), UUID(upload_id))
