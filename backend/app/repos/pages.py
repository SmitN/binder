from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.page import Page
from app.repos._base import get_scoped, list_scoped


async def create_page(
    session: AsyncSession,
    firm_id: UUID,
    *,
    upload_id: UUID,
    page_number: int,
    s3_image_key: str,
) -> Page:
    page = Page(
        firm_id=firm_id, upload_id=upload_id, page_number=page_number, s3_image_key=s3_image_key
    )
    session.add(page)
    await session.flush()
    return page


async def get_page(session: AsyncSession, firm_id: UUID, page_id: UUID) -> Page | None:
    return await get_scoped(session, Page, firm_id, page_id)


async def list_pages_by_upload(
    session: AsyncSession, firm_id: UUID, upload_id: UUID
) -> Sequence[Page]:
    return await list_scoped(session, Page, firm_id, upload_id=upload_id)
