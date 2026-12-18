from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import UploadedBy, UploadStatus
from app.models.upload import Upload
from app.repos._base import get_scoped


async def create_upload(
    session: AsyncSession,
    firm_id: UUID,
    *,
    engagement_id: UUID,
    uploaded_by: UploadedBy,
    original_filename: str,
    s3_key: str,
    mime: str,
    status: UploadStatus = UploadStatus.RECEIVED,
    upload_id: UUID | None = None,
) -> Upload:
    upload = Upload(
        firm_id=firm_id,
        engagement_id=engagement_id,
        uploaded_by=uploaded_by,
        original_filename=original_filename,
        s3_key=s3_key,
        mime=mime,
        status=status,
    )
    # The storage key embeds the upload id, so callers that store the object first
    # pick the id themselves.
    if upload_id is not None:
        upload.id = upload_id
    session.add(upload)
    await session.flush()
    return upload


async def get_upload(session: AsyncSession, firm_id: UUID, upload_id: UUID) -> Upload | None:
    return await get_scoped(session, Upload, firm_id, upload_id)


async def list_uploads_by_engagement(
    session: AsyncSession, firm_id: UUID, engagement_id: UUID
) -> Sequence[Upload]:
    stmt = (
        select(Upload)
        .where(Upload.firm_id == firm_id, Upload.engagement_id == engagement_id)
        .order_by(Upload.created_at, Upload.id)
    )
    return (await session.execute(stmt)).scalars().all()


async def set_upload_status(
    session: AsyncSession, firm_id: UUID, upload_id: UUID, status: UploadStatus
) -> Upload | None:
    upload = await get_scoped(session, Upload, firm_id, upload_id)
    if upload is None:
        return None
    upload.status = status
    await session.flush()
    return upload


async def count_uploads_in_status(
    session: AsyncSession, firm_id: UUID, engagement_id: UUID, statuses: Sequence[UploadStatus]
) -> int:
    stmt = select(func.count()).where(
        Upload.firm_id == firm_id,
        Upload.engagement_id == engagement_id,
        Upload.status.in_(statuses),
    )
    return int((await session.execute(stmt)).scalar_one())


async def delete_upload(session: AsyncSession, firm_id: UUID, upload_id: UUID) -> None:
    """Delete the upload row only. Delete its pages (and derived rows) first with
    app.repos.pages.delete_pages_for_upload."""
    await session.execute(delete(Upload).where(Upload.firm_id == firm_id, Upload.id == upload_id))
