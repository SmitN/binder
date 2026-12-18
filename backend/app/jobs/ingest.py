"""Ingest stage: split an upload into page images + text layers and create `pages`
rows. Contract in docs/ARCHITECTURE.md ("Pipeline contracts").

Idempotent: re-running replaces the upload's pages (and anything derived from them).
Logs carry ids and exception type names only, never filenames or content.
"""

import asyncio
import logging
import uuid
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs import pipeline
from app.jobs._runtime import run_in_session
from app.models.enums import PageStatus, UploadStatus
from app.models.upload import Upload
from app.repos.pages import create_page, delete_pages_for_upload
from app.repos.uploads import get_upload, set_upload_status
from app.services import imaging
from app.services.storage import Storage, get_storage, object_key

logger = logging.getLogger(__name__)


def page_image_key(firm_id: UUID, engagement_id: UUID, page_id: UUID) -> str:
    return object_key(firm_id, engagement_id, "pages", f"{page_id}.png")


def page_text_key(firm_id: UUID, engagement_id: UUID, page_id: UUID) -> str:
    return object_key(firm_id, engagement_id, "pages", f"{page_id}.txt")


def page_object_keys(firm_id: UUID, engagement_id: UUID, page_ids: list[UUID]) -> list[str]:
    keys: list[str] = []
    for page_id in page_ids:
        keys.append(page_image_key(firm_id, engagement_id, page_id))
        keys.append(page_text_key(firm_id, engagement_id, page_id))
    return keys


def delete_objects(storage: Storage, keys: list[str]) -> None:
    """Best-effort delete. Logs only the exception type."""
    for key in keys:
        try:
            storage.delete(key)
        except Exception as exc:
            logger.warning("storage delete failed error=%s", type(exc).__name__)


async def run_ingest(
    session: AsyncSession, firm_id: UUID, upload_id: UUID, storage: Storage
) -> UploadStatus | None:
    """Returns the upload's final status, or None if the upload doesn't exist."""
    upload = await get_upload(session, firm_id, upload_id)
    if upload is None:
        logger.warning("ingest: upload not found upload_id=%s", upload_id)
        return None
    engagement_id = upload.engagement_id
    upload.status = UploadStatus.PROCESSING
    await session.commit()

    written: list[str] = []
    try:
        rendered = await _render(storage, upload)
        # A savepoint, so a failure halfway through restores the previous pages
        # instead of leaving a partial set.
        async with session.begin_nested():
            replaced = await delete_pages_for_upload(session, firm_id, upload_id)
            await _store_pages(session, storage, upload, rendered, written)
    except imaging.EncryptedPDFError:
        delete_objects(storage, written)
        return await _finish(session, firm_id, upload_id, UploadStatus.NEEDS_PASSWORD)
    except Exception as exc:
        delete_objects(storage, written)
        logger.warning("ingest failed upload_id=%s error=%s", upload_id, type(exc).__name__)
        return await _finish(session, firm_id, upload_id, UploadStatus.FAILED)

    await _finish(session, firm_id, upload_id, UploadStatus.PROCESSED)
    delete_objects(storage, page_object_keys(firm_id, engagement_id, replaced))
    logger.info("ingest done upload_id=%s pages=%d", upload_id, len(rendered))
    pipeline.after_ingest(firm_id, upload_id)
    return UploadStatus.PROCESSED


def ingest_job(firm_id: str, upload_id: str) -> None:
    """RQ entrypoint. Arguments are UUID strings only."""
    run_in_session(
        lambda session: run_ingest(session, UUID(firm_id), UUID(upload_id), get_storage())
    )


async def _render(storage: Storage, upload: Upload) -> list[imaging.RenderedPage]:
    data = storage.get_bytes(upload.s3_key)
    kind = imaging.detect_kind(data)
    if kind is None:
        raise imaging.ImagingError("unsupported file type")
    # Rendering and OSD are CPU-bound and synchronous; keep the event loop free.
    pages = await asyncio.to_thread(imaging.split_to_pages, data, kind)
    if not pages:
        raise imaging.ImagingError("no pages")
    return pages


async def _store_pages(
    session: AsyncSession,
    storage: Storage,
    upload: Upload,
    rendered: list[imaging.RenderedPage],
    written: list[str],
) -> None:
    for number, page in enumerate(rendered, start=1):
        page_id = uuid.uuid4()
        image_key = page_image_key(upload.firm_id, upload.engagement_id, page_id)
        text_key = page_text_key(upload.firm_id, upload.engagement_id, page_id)
        storage.put_bytes(image_key, page.png, "image/png")
        written.append(image_key)
        storage.put_bytes(text_key, page.text.encode("utf-8"), "text/plain; charset=utf-8")
        written.append(text_key)
        await create_page(
            session,
            upload.firm_id,
            page_id=page_id,
            upload_id=upload.id,
            page_number=number,
            s3_image_key=image_key,
            status=PageStatus.READY,
            rotation_applied=page.rotation_applied,
            quality_score=page.quality_score,
        )


async def _finish(
    session: AsyncSession, firm_id: UUID, upload_id: UUID, status: UploadStatus
) -> UploadStatus:
    await set_upload_status(session, firm_id, upload_id, status)
    await session.commit()
    return status
