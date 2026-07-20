from collections.abc import Sequence
from uuid import UUID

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
