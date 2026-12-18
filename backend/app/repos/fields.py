from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.field import Field
from app.repos._base import get_scoped, list_scoped


async def create_field(
    session: AsyncSession,
    firm_id: UUID,
    *,
    document_id: UUID,
    field_key: str,
    value_raw: str,
    confidence: float,
    source_page_id: UUID,
    value_normalized: str | None = None,
) -> Field:
    field = Field(
        firm_id=firm_id,
        document_id=document_id,
        field_key=field_key,
        value_raw=value_raw,
        value_normalized=value_normalized,
        confidence=confidence,
        source_page_id=source_page_id,
    )
    session.add(field)
    await session.flush()
    return field


async def get_field(session: AsyncSession, firm_id: UUID, field_id: UUID) -> Field | None:
    return await get_scoped(session, Field, firm_id, field_id)


async def list_fields_by_document(
    session: AsyncSession, firm_id: UUID, document_id: UUID
) -> Sequence[Field]:
    return await list_scoped(session, Field, firm_id, document_id=document_id)


# --- review-side queries (review engineer) -----------------------------------


async def list_fields_for_documents(
    session: AsyncSession, firm_id: UUID, document_ids: Sequence[UUID]
) -> Sequence[Field]:
    if not document_ids:
        return []
    stmt = select(Field).where(Field.firm_id == firm_id, Field.document_id.in_(document_ids))
    result = await session.execute(stmt)
    return result.scalars().all()


async def delete_fields_for_document(
    session: AsyncSession, firm_id: UUID, document_id: UUID
) -> list[UUID]:
    """Deletes a document's fields (doc_type change) and returns the deleted ids."""
    fields = await list_scoped(session, Field, firm_id, document_id=document_id)
    deleted = [field.id for field in fields]
    for field in fields:
        await session.delete(field)
    await session.flush()
    return deleted
