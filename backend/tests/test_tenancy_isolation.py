from app.repos.documents import get_document, list_documents_by_engagement
from app.repos.fields import get_field, list_fields_by_document
from app.repos.uploads import get_upload, list_uploads_by_engagement
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import FirmFixture


async def test_uploads_cross_tenant_isolation(
    db_session: AsyncSession, two_firms: tuple[FirmFixture, FirmFixture]
) -> None:
    firm_a, firm_b = two_firms

    assert await get_upload(db_session, firm_a.firm.id, firm_a.upload.id) is not None
    assert await get_upload(db_session, firm_b.firm.id, firm_a.upload.id) is None

    own = await list_uploads_by_engagement(db_session, firm_a.firm.id, firm_a.engagement.id)
    assert [u.id for u in own] == [firm_a.upload.id]

    cross = await list_uploads_by_engagement(db_session, firm_b.firm.id, firm_a.engagement.id)
    assert list(cross) == []


async def test_documents_cross_tenant_isolation(
    db_session: AsyncSession, two_firms: tuple[FirmFixture, FirmFixture]
) -> None:
    firm_a, firm_b = two_firms

    assert await get_document(db_session, firm_a.firm.id, firm_a.document.id) is not None
    assert await get_document(db_session, firm_b.firm.id, firm_a.document.id) is None

    own = await list_documents_by_engagement(db_session, firm_a.firm.id, firm_a.engagement.id)
    assert [d.id for d in own] == [firm_a.document.id]

    cross = await list_documents_by_engagement(db_session, firm_b.firm.id, firm_a.engagement.id)
    assert list(cross) == []


async def test_fields_cross_tenant_isolation(
    db_session: AsyncSession, two_firms: tuple[FirmFixture, FirmFixture]
) -> None:
    firm_a, firm_b = two_firms

    assert await get_field(db_session, firm_a.firm.id, firm_a.field.id) is not None
    assert await get_field(db_session, firm_b.firm.id, firm_a.field.id) is None

    own = await list_fields_by_document(db_session, firm_a.firm.id, firm_a.document.id)
    assert [f.id for f in own] == [firm_a.field.id]

    cross = await list_fields_by_document(db_session, firm_b.firm.id, firm_a.document.id)
    assert list(cross) == []
