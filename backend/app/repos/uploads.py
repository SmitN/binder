from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import UploadedBy, UploadStatus
from app.models.upload import Upload
from app.repos._base import get_scoped, list_scoped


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
    session.add(upload)
    await session.flush()
    return upload


async def get_upload(session: AsyncSession, firm_id: UUID, upload_id: UUID) -> Upload | None:
    return await get_scoped(session, Upload, firm_id, upload_id)


async def list_uploads_by_engagement(
    session: AsyncSession, firm_id: UUID, engagement_id: UUID
) -> Sequence[Upload]:
    return await list_scoped(session, Upload, firm_id, engagement_id=engagement_id)
