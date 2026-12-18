"""Uploads: receive files, unlock encrypted PDFs, retry, delete. See docs/ARCHITECTURE.md.

Filenames are shown to the firm's own users but never logged; unlock passwords are
used in-request only (never stored, queued, logged or echoed in errors).
"""

import os
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app import queue
from app.config import get_settings
from app.db import get_db
from app.dependencies import CurrentUser, current_user, require_role
from app.jobs.ingest import delete_objects, ingest_job, page_object_keys
from app.models.engagement import Engagement
from app.models.enums import EngagementStatus, UploadedBy, UploadStatus, UserRole
from app.models.upload import Upload
from app.repos.audit_log import create_audit_log_entry
from app.repos.engagements import change_engagement_status, get_engagement
from app.repos.pages import count_pages_by_upload, delete_pages_for_upload
from app.repos.uploads import create_upload, delete_upload, get_upload, list_uploads_by_engagement
from app.schemas.uploads import MAX_PASSWORD_LENGTH, UnlockRequest, UploadOut
from app.services import imaging
from app.services.guards import require_editable_engagement
from app.services.storage import Storage, get_storage, object_key

router = APIRouter(tags=["uploads"])

MAX_FILENAME_LENGTH = 255
# A request's files are all held in memory while being validated, so bound the
# batch as well as each file (security review M4).
MAX_FILES_PER_REQUEST = 25
MAX_REQUEST_MB = 200
_READ_CHUNK = 1024 * 1024


@dataclass(frozen=True)
class _AcceptedFile:
    filename: str
    data: bytes
    kind: imaging.FileKind


def _upload_out(upload: Upload, page_count: int = 0) -> UploadOut:
    return UploadOut(
        id=upload.id,
        engagement_id=upload.engagement_id,
        original_filename=upload.original_filename,
        mime=upload.mime,
        status=upload.status,
        page_count=page_count,
        created_at=upload.created_at,
    )


def _clean_filename(raw: str | None) -> str:
    # Browsers may send a full client path; keep only the last segment.
    name = os.path.basename((raw or "").replace("\\", "/")).strip()
    return name[:MAX_FILENAME_LENGTH] or "upload"


async def _read_limited(file: UploadFile, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    size = 0
    while chunk := await file.read(_READ_CHUNK):
        size += len(chunk)
        if size > max_bytes:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE,
                f"each file must be at most {get_settings().max_upload_mb} MB",
            )
        chunks.append(chunk)
    return b"".join(chunks)


async def _accept(files: Sequence[UploadFile]) -> list[_AcceptedFile]:
    """Validate every file before storing any, so a bad file rejects the batch."""
    if len(files) > MAX_FILES_PER_REQUEST:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"upload at most {MAX_FILES_PER_REQUEST} files at a time",
        )
    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    budget = MAX_REQUEST_MB * 1024 * 1024
    accepted: list[_AcceptedFile] = []
    for file in files:
        data = await _read_limited(file, max_bytes)
        budget -= len(data)
        if budget < 0:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE,
                f"one upload may total at most {MAX_REQUEST_MB} MB; split it up",
            )
        kind = imaging.detect_kind(data)
        if kind is None:
            raise HTTPException(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                "unsupported file type: upload PDF, PNG, JPEG, HEIC or TIFF",
            )
        accepted.append(_AcceptedFile(_clean_filename(file.filename), data, kind))
    return accepted


async def _mark_processing(session: AsyncSession, engagement: Engagement, trigger: str) -> None:
    # Any upload that hasn't been through the pipeline holds the engagement in
    # processing; the validate stage moves it on to review. A system transition
    # (user_id=None) even though a user's action caused it.
    if engagement.status in (EngagementStatus.INTAKE, EngagementStatus.REVIEW):
        await change_engagement_status(
            session, engagement, EngagementStatus.PROCESSING, user_id=None, trigger=trigger
        )


async def _upload_or_404(session: AsyncSession, user: CurrentUser, upload_id: UUID) -> Upload:
    upload = await get_upload(session, user.firm_id, upload_id)
    if upload is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "upload not found")
    return upload


@router.post(
    "/engagements/{engagement_id}/uploads",
    response_model=list[UploadOut],
    status_code=status.HTTP_201_CREATED,
)
async def create_uploads_route(
    engagement_id: UUID,
    files: Annotated[list[UploadFile], File()],
    session: AsyncSession = Depends(get_db),
    storage: Storage = Depends(get_storage),
    user: CurrentUser = Depends(current_user),
) -> list[UploadOut]:
    engagement = await require_editable_engagement(session, user.firm_id, engagement_id)
    accepted = await _accept(files)

    uploads: list[Upload] = []
    for item in accepted:
        upload_id = uuid.uuid4()
        key = object_key(
            user.firm_id,
            engagement.id,
            "uploads",
            f"{upload_id}{imaging.EXTENSION_BY_KIND[item.kind]}",
        )
        storage.put_bytes(key, item.data, imaging.MIME_BY_KIND[item.kind])
        uploads.append(
            await create_upload(
                session,
                user.firm_id,
                upload_id=upload_id,
                engagement_id=engagement.id,
                uploaded_by=UploadedBy.USER,
                original_filename=item.filename,
                s3_key=key,
                mime=imaging.MIME_BY_KIND[item.kind],
            )
        )
    await _mark_processing(session, engagement, "upload")
    await session.commit()

    # Enqueue only after commit so the worker can see the rows.
    for upload in uploads:
        queue.enqueue(ingest_job, str(user.firm_id), str(upload.id))
    return [_upload_out(upload) for upload in uploads]


@router.get("/engagements/{engagement_id}/uploads", response_model=list[UploadOut])
async def list_uploads_route(
    engagement_id: UUID,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> list[UploadOut]:
    if await get_engagement(session, user.firm_id, engagement_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "engagement not found")
    uploads = await list_uploads_by_engagement(session, user.firm_id, engagement_id)
    counts = await count_pages_by_upload(session, user.firm_id, [u.id for u in uploads])
    return [_upload_out(upload, counts.get(upload.id, 0)) for upload in uploads]


@router.post("/uploads/{upload_id}/unlock", response_model=UploadOut)
async def unlock_upload_route(
    upload_id: UUID,
    body: UnlockRequest,
    session: AsyncSession = Depends(get_db),
    storage: Storage = Depends(get_storage),
    user: CurrentUser = Depends(current_user),
) -> UploadOut:
    upload = await _upload_or_404(session, user, upload_id)
    engagement = await require_editable_engagement(session, user.firm_id, upload.engagement_id)
    password = body.password.get_secret_value()
    if not 1 <= len(password) <= MAX_PASSWORD_LENGTH:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"password must be 1 to {MAX_PASSWORD_LENGTH} characters",
        )
    if upload.status is not UploadStatus.NEEDS_PASSWORD:
        raise HTTPException(status.HTTP_409_CONFLICT, "upload is not waiting for a password")
    try:
        decrypted = imaging.decrypt_pdf(storage.get_bytes(upload.s3_key), password)
    except imaging.EncryptedPDFError:
        # `from None`: nothing about the password may ride along on the traceback.
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "wrong password") from None
    except imaging.ImagingError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "file could not be decrypted") from None
    # Overwrite the original: the encrypted copy is useless to every later stage.
    storage.put_bytes(upload.s3_key, decrypted, imaging.MIME_BY_KIND[imaging.FileKind.PDF])
    upload.status = UploadStatus.RECEIVED
    await _mark_processing(session, engagement, "unlock")
    await session.commit()
    queue.enqueue(ingest_job, str(user.firm_id), str(upload.id))
    return _upload_out(upload)


@router.post("/uploads/{upload_id}/retry", response_model=UploadOut)
async def retry_upload_route(
    upload_id: UUID,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> UploadOut:
    upload = await _upload_or_404(session, user, upload_id)
    engagement = await require_editable_engagement(session, user.firm_id, upload.engagement_id)
    if upload.status is not UploadStatus.FAILED:
        raise HTTPException(status.HTTP_409_CONFLICT, "only a failed upload can be retried")
    upload.status = UploadStatus.RECEIVED
    await _mark_processing(session, engagement, "retry")
    await session.commit()
    queue.enqueue(ingest_job, str(user.firm_id), str(upload.id))
    return _upload_out(upload)


@router.delete("/uploads/{upload_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_upload_route(
    upload_id: UUID,
    session: AsyncSession = Depends(get_db),
    storage: Storage = Depends(get_storage),
    admin: CurrentUser = Depends(require_role(UserRole.ADMIN)),
) -> Response:
    """Remove a wrong-client upload and everything derived from it (pages, documents,
    fields, flags, every stored object). Admin only: it's usually a PII incident."""
    upload = await _upload_or_404(session, admin, upload_id)
    engagement = await require_editable_engagement(session, admin.firm_id, upload.engagement_id)
    original_key, engagement_id = upload.s3_key, upload.engagement_id
    snapshot = {
        "engagement_id": str(engagement_id),
        "mime": upload.mime,
        "status": upload.status.value,
    }

    page_ids = await delete_pages_for_upload(session, admin.firm_id, upload_id)
    await delete_upload(session, admin.firm_id, upload_id)
    await create_audit_log_entry(
        session,
        admin.firm_id,
        user_id=admin.user_id,
        action="delete_upload",
        entity_type="upload",
        entity_id=upload_id,
        before={**snapshot, "page_count": len(page_ids)},
        after=None,
    )
    remaining = await list_uploads_by_engagement(session, admin.firm_id, engagement_id)
    if not remaining and engagement.status is EngagementStatus.PROCESSING:
        await change_engagement_status(
            session, engagement, EngagementStatus.INTAKE, user_id=None, trigger="delete_upload"
        )
    elif remaining:
        # The deleted upload may have been the last one still processing, and its
        # documents fed duplicate / expected-document rules.
        from app.jobs.validate import refresh_engagement_status, revalidate_engagement

        await revalidate_engagement(session, admin.firm_id, engagement_id)
        await refresh_engagement_status(session, admin.firm_id, engagement_id)
    await session.commit()

    delete_objects(
        storage, [original_key, *page_object_keys(admin.firm_id, engagement_id, page_ids)]
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
