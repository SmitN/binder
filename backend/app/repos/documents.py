from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import Text, select
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document import Document
from app.models.enums import DocType, DocumentStatus
from app.repos._base import get_scoped, list_scoped


async def create_document(
    session: AsyncSession,
    firm_id: UUID,
    *,
    engagement_id: UUID,
    doc_type: DocType,
    page_ids: list[str] | None = None,
    status: DocumentStatus = DocumentStatus.CLASSIFIED,
) -> Document:
    document = Document(
        firm_id=firm_id,
        engagement_id=engagement_id,
        doc_type=doc_type,
        page_ids=page_ids if page_ids is not None else [],
        status=status,
    )
    session.add(document)
    await session.flush()
    return document


async def get_document(session: AsyncSession, firm_id: UUID, document_id: UUID) -> Document | None:
    return await get_scoped(session, Document, firm_id, document_id)


async def list_documents_by_engagement(
    session: AsyncSession, firm_id: UUID, engagement_id: UUID
) -> Sequence[Document]:
    return await list_scoped(session, Document, firm_id, engagement_id=engagement_id)


# --- pipeline (AI-pipeline engineer) -----------------------------------------


async def list_documents_for_pages(
    session: AsyncSession, firm_id: UUID, page_ids: Sequence[UUID]
) -> Sequence[Document]:
    """Documents built from any of these pages (e.g. one upload's pages)."""
    if not page_ids:
        return []
    stmt = select(Document).where(
        Document.firm_id == firm_id,
        Document.page_ids.has_any(array([str(p) for p in page_ids], type_=Text)),
    )
    return (await session.execute(stmt)).scalars().all()


async def delete_document(session: AsyncSession, firm_id: UUID, document_id: UUID) -> None:
    """Delete one document row. Delete its fields first."""
    document = await get_scoped(session, Document, firm_id, document_id)
    if document is not None:
        await session.delete(document)
        await session.flush()
