"""Classify stage: one LLM call per page -> doc_type, year, payer hint, continuation."""

import logging
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs import pipeline
from app.jobs._pages import load_page
from app.jobs._runtime import run_in_session
from app.models.enums import DocType, PageStatus
from app.models.page import Page
from app.repos.pages import list_pages_by_upload
from app.repos.uploads import get_upload
from app.services.llm import LLMClient, LLMError, PageClassification, get_llm, unclassifiable
from app.services.storage import Storage, get_storage

logger = logging.getLogger(__name__)

MANUAL_CONFIDENCE = 1.0


def needs_classification(page: Page) -> bool:
    """Ready pages, plus earlier attempts that failed (OTHER at confidence 0).
    Pages a human classified (confidence 1.0) or the model already classified
    are left alone, so a re-run is cheap and never overwrites people."""
    if page.status == PageStatus.READY:
        return True
    return (
        page.status == PageStatus.CLASSIFIED
        and page.doc_type == DocType.OTHER
        and (page.classify_confidence or 0.0) == 0.0
    )


def apply_classification(page: Page, result: PageClassification) -> None:
    doc_type = result.doc_type if result.doc_type in DocType else DocType.OTHER
    page.doc_type = doc_type
    page.tax_year_detected = result.tax_year
    page.payer_hint = result.payer_hint
    page.is_continuation = result.is_continuation
    page.classify_confidence = min(result.confidence, 0.99)
    page.status = PageStatus.CLASSIFIED


async def run_classify(
    session: AsyncSession, firm_id: UUID, upload_id: UUID, storage: Storage, llm: LLMClient
) -> bool:
    """Returns False when the upload doesn't exist (nothing to continue with)."""
    upload = await get_upload(session, firm_id, upload_id)
    if upload is None:
        logger.warning("classify: upload not found upload_id=%s", upload_id)
        return False
    pages = [p for p in await list_pages_by_upload(session, firm_id, upload_id)
             if needs_classification(p)]
    for page in pages:
        image, text = load_page(storage, firm_id, upload.engagement_id, page)
        try:
            result = await llm.classify_page(session, firm_id, image_png=image, text_layer=text,
                                             engagement_id=upload.engagement_id)
        except LLMError as exc:
            logger.warning("classify failed page_id=%s error=%s", page.id, type(exc).__name__)
            result = unclassifiable()
        apply_classification(page, result)
    await session.commit()
    logger.info("classify done upload_id=%s pages=%d", upload_id, len(pages))
    return True


def classify_job(firm_id: str, upload_id: str) -> None:
    """RQ entrypoint. Arguments are UUID strings only."""
    ok = run_in_session(lambda s: run_classify(s, UUID(firm_id), UUID(upload_id),
                                               get_storage(), get_llm()))
    if ok:
        pipeline.after_classify(UUID(firm_id), UUID(upload_id))
