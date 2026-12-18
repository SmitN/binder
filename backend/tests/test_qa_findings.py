"""QA findings from the live end-to-end pass, kept as regression tests once fixed."""

import io

import pytest
from app.models.enums import DocType, DocumentStatus, EngagementStatus
from app.services.storage import InMemoryStorage
from httpx import AsyncClient
from openpyxl import load_workbook
from pypdf import PdfReader
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import AuthedUser
from tests.review_support import W2_FIELDS, add_document, make_engagement


async def test_workpaper_masks_full_ssn_in_1099_recipient_tin(
    client: AsyncClient, db_session: AsyncSession, storage: InMemoryStorage, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    await add_document(
        db_session, storage, eng, doc_type=DocType.FORM_1099_INT, payer_name="Big Bank",
        fields={"recipient_tin": ("123-45-6789", 0.98), "payer_tin": ("12-3456789", 0.98)},
    )
    resp = await client.get(
        f"/api/engagements/{eng.engagement.id}/export/workpaper.xlsx", headers=admin.headers
    )
    assert resp.status_code == 200
    book = load_workbook(io.BytesIO(resp.content))
    values = [c for row in book["1099-INT"].iter_rows(values_only=True) for c in row]
    assert "123-45-6789" not in values
    assert "***-**-6789" in values


async def test_waiving_expectation_clears_expected_missing_flag(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    from app.jobs.validate import revalidate_engagement

    eng = await make_engagement(db_session, admin.firm_id)
    eid = eng.engagement.id
    resp = await client.post(
        f"/api/engagements/{eid}/expected-documents", headers=admin.headers,
        json={"doc_type": "1098"},
    )
    assert resp.status_code == 201
    await revalidate_engagement(db_session, admin.firm_id, eid)
    await db_session.flush()
    flags = (await client.get(f"/api/engagements/{eid}/flags", headers=admin.headers)).json()
    assert [f["rule_key"] for f in flags] == ["expected_missing"]

    resp = await client.patch(
        f"/api/expected-documents/{resp.json()['id']}", headers=admin.headers,
        json={"status": "waived"},
    )
    assert resp.status_code == 200
    flags = (await client.get(f"/api/engagements/{eid}/flags", headers=admin.headers)).json()
    assert flags == []


async def test_from_prior_year_without_prior_engagement_is_404(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    resp = await client.post(
        f"/api/engagements/{eng.engagement.id}/expected-documents/from-prior-year",
        headers=admin.headers,
    )
    # A 404 (not 201 []) so the UI can say "No prior year on file" rather than
    # "nothing new to copy"; PRODUCT.md 3.7 AC2 was updated to match.
    assert resp.status_code == 404


async def test_binder_lists_rejected_documents(
    client: AsyncClient, db_session: AsyncSession, storage: InMemoryStorage, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    await add_document(db_session, storage, eng, fields=W2_FIELDS)
    await add_document(
        db_session, storage, eng, doc_type=DocType.FORM_1099_DIV, payer_name="Dup Broker",
        status=DocumentStatus.REJECTED,
    )
    resp = await client.get(
        f"/api/engagements/{eng.engagement.id}/export/binder.pdf", headers=admin.headers
    )
    text = "".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(resp.content)).pages)
    assert "Rejected" in text and "Dup Broker" in text


async def test_workpaper_draft_marking_per_spec(
    client: AsyncClient, db_session: AsyncSession, storage: InMemoryStorage, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id, status=EngagementStatus.REVIEW)
    await add_document(db_session, storage, eng, fields=W2_FIELDS)
    resp = await client.get(
        f"/api/engagements/{eng.engagement.id}/export/workpaper.xlsx", headers=admin.headers
    )
    book = load_workbook(io.BytesIO(resp.content))
    first_row = [c.value for c in book["Summary"][1]]
    assert any(isinstance(v, str) and "DRAFT" in v for v in first_row)
    ver = [c for row in book["Verification"].iter_rows(min_row=2, values_only=True) for c in row]
    assert "unverified" in ver


def test_db_engine_hides_sql_parameters_in_errors() -> None:
    """Regression guard: the pre-4d810d0 API logged SQL parameters (client name,
    external_ref with an SSN) in api.log on a DataError (PRODUCT P4)."""
    from app.db import engine

    assert engine.sync_engine.hide_parameters is True


async def test_client_name_with_nul_byte_is_422(client: AsyncClient, admin: AuthedUser) -> None:
    """Regression guard: a NUL byte used to reach Postgres and 500 (fixed in 4d810d0)."""
    try:
        resp = await client.post(
            "/api/clients", headers=admin.headers, json={"display_name": "Jane\x00Doe"}
        )
    except Exception:  # ASGI transport re-raises the unhandled DataError
        pytest.fail("unhandled exception (500)")
    assert resp.status_code == 422


async def test_complete_engagement_blocks_every_mutation(
    client: AsyncClient, db_session: AsyncSession, storage: InMemoryStorage, admin: AuthedUser
) -> None:
    """PRODUCT 3.9 AC4 / 3.3: passes (regression guard)."""
    eng = await make_engagement(db_session, admin.firm_id, status=EngagementStatus.COMPLETE)
    doc, fields = await add_document(db_session, storage, eng, fields=W2_FIELDS)
    h = admin.headers
    checks = [
        await client.patch(f"/api/fields/{fields[0].id}", headers=h, json={"action": "verify"}),
        await client.post(f"/api/documents/{doc.id}/verify", headers=h),
        await client.patch(f"/api/documents/{doc.id}", headers=h, json={"status": "rejected"}),
        await client.patch(f"/api/pages/{eng.pages[0].id}", headers=h, json={"rotation": 90}),
        await client.post(
            f"/api/engagements/{eng.engagement.id}/expected-documents", headers=h,
            json={"doc_type": "1098"},
        ),
    ]
    assert [r.status_code for r in checks] == [409] * len(checks)
