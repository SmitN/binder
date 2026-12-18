from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import Text, delete, func, or_, select
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document import Document
from app.models.field import Field
from app.models.flag import Flag
from app.models.page import Page
from app.models.upload import Upload
from app.repos._base import get_scoped


async def create_page(
    session: AsyncSession,
    firm_id: UUID,
    *,
    upload_id: UUID,
    page_number: int,
    s3_image_key: str,
    page_id: UUID | None = None,
    status: str = "pending",
    rotation_applied: int = 0,
    quality_score: float | None = None,
) -> Page:
    page = Page(
        firm_id=firm_id,
        upload_id=upload_id,
        page_number=page_number,
        s3_image_key=s3_image_key,
        status=status,
        rotation_applied=rotation_applied,
        quality_score=quality_score,
    )
    if page_id is not None:
        page.id = page_id
    session.add(page)
    await session.flush()
    return page


async def get_page(session: AsyncSession, firm_id: UUID, page_id: UUID) -> Page | None:
    return await get_scoped(session, Page, firm_id, page_id)


async def list_pages_by_upload(
    session: AsyncSession, firm_id: UUID, upload_id: UUID
) -> Sequence[Page]:
    stmt = (
        select(Page)
        .where(Page.firm_id == firm_id, Page.upload_id == upload_id)
        .order_by(Page.page_number)
    )
    return (await session.execute(stmt)).scalars().all()


async def list_pages_by_engagement(
    session: AsyncSession, firm_id: UUID, engagement_id: UUID, *, upload_id: UUID | None = None
) -> Sequence[Page]:
    stmt = (
        select(Page)
        .join(Upload, Upload.id == Page.upload_id)
        .where(
            Page.firm_id == firm_id,
            Upload.firm_id == firm_id,
            Upload.engagement_id == engagement_id,
        )
        .order_by(Upload.created_at, Upload.id, Page.page_number)
    )
    if upload_id is not None:
        stmt = stmt.where(Page.upload_id == upload_id)
    return (await session.execute(stmt)).scalars().all()


async def count_pages_by_upload(
    session: AsyncSession, firm_id: UUID, upload_ids: Sequence[UUID]
) -> dict[UUID, int]:
    if not upload_ids:
        return {}
    stmt = (
        select(Page.upload_id, func.count())
        .where(Page.firm_id == firm_id, Page.upload_id.in_(upload_ids))
        .group_by(Page.upload_id)
    )
    rows = (await session.execute(stmt)).all()
    return {upload_id: count for upload_id, count in rows}


def _text_array(values: Sequence[UUID]) -> array[str]:
    # jsonb ?| wants text[]
    return array([str(value) for value in values], type_=Text)


async def delete_pages_for_upload(
    session: AsyncSession, firm_id: UUID, upload_id: UUID
) -> list[UUID]:
    """Delete an upload's pages plus every row derived from them: documents built
    from any of these pages, their fields (and fields sourced from these pages), and
    flags that point at those fields. Returns the deleted page ids so the caller can
    remove the stored objects."""
    page_ids = list(
        (
            await session.execute(
                select(Page.id).where(Page.firm_id == firm_id, Page.upload_id == upload_id)
            )
        )
        .scalars()
        .all()
    )
    if not page_ids:
        return []
    doc_ids = list(
        (
            await session.execute(
                select(Document.id).where(
                    Document.firm_id == firm_id,
                    Document.page_ids.has_any(_text_array(page_ids)),
                )
            )
        )
        .scalars()
        .all()
    )
    field_ids = list(
        (
            await session.execute(
                select(Field.id).where(
                    Field.firm_id == firm_id,
                    or_(Field.source_page_id.in_(page_ids), Field.document_id.in_(doc_ids)),
                )
            )
        )
        .scalars()
        .all()
    )
    if field_ids:
        await session.execute(
            delete(Flag).where(
                Flag.firm_id == firm_id, Flag.related_field_ids.has_any(_text_array(field_ids))
            )
        )
        await session.execute(
            delete(Field).where(Field.firm_id == firm_id, Field.id.in_(field_ids))
        )
    if doc_ids:
        await session.execute(
            delete(Document).where(Document.firm_id == firm_id, Document.id.in_(doc_ids))
        )
    await session.execute(delete(Page).where(Page.firm_id == firm_id, Page.id.in_(page_ids)))
    return page_ids
