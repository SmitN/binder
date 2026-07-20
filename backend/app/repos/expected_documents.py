from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import DocType, ExpectedDocumentSource, ExpectedDocumentStatus
from app.models.expected_document import ExpectedDocument
from app.repos._base import get_scoped, list_scoped


async def create_expected_document(
    session: AsyncSession,
    firm_id: UUID,
    *,
    engagement_id: UUID,
    doc_type: DocType,
    source: ExpectedDocumentSource,
    payer_name: str | None = None,
    status: ExpectedDocumentStatus = ExpectedDocumentStatus.EXPECTED,
) -> ExpectedDocument:
    expected_document = ExpectedDocument(
        firm_id=firm_id,
        engagement_id=engagement_id,
        doc_type=doc_type,
        payer_name=payer_name,
        source=source,
        status=status,
    )
    session.add(expected_document)
    await session.flush()
    return expected_document


async def get_expected_document(
    session: AsyncSession, firm_id: UUID, expected_document_id: UUID
) -> ExpectedDocument | None:
    return await get_scoped(session, ExpectedDocument, firm_id, expected_document_id)


async def list_expected_documents_by_engagement(
    session: AsyncSession, firm_id: UUID, engagement_id: UUID
) -> Sequence[ExpectedDocument]:
    return await list_scoped(session, ExpectedDocument, firm_id, engagement_id=engagement_id)
