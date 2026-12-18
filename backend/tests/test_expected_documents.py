"""Expected-documents checklist routes."""

import uuid

import pytest
from app.models.enums import (
    DocType,
    DocumentStatus,
    EngagementStatus,
    ExpectedDocumentSource,
    ExpectedDocumentStatus,
)
from app.repos.audit_log import list_audit_log
from app.repos.expected_documents import create_expected_document
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import AuthedUser
from tests.review_support import add_document, make_engagement


async def test_create_and_list_expected_documents(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    url = f"/api/engagements/{eng.engagement.id}/expected-documents"
    resp = await client.post(url, json={"doc_type": "1099-INT", "payer_name": " Big Bank "}, headers=admin.headers)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["payer_name"] == "Big Bank"
    assert body["source"] == "manual"
    assert body["status"] == "expected"
    resp = await client.post(url, json={"doc_type": "W2"}, headers=admin.headers)
    assert resp.status_code == 201

    listed = await client.get(url, headers=admin.headers)
    assert [r["doc_type"] for r in listed.json()] == ["W2", "1099-INT"]
    entries = [
        e for e in await list_audit_log(db_session, admin.firm_id)
        if e.action == "create_expected_document"
    ]
    assert len(entries) == 2


async def test_duplicate_expected_document_is_409(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    url = f"/api/engagements/{eng.engagement.id}/expected-documents"
    await client.post(url, json={"doc_type": "W2", "payer_name": "Acme"}, headers=admin.headers)
    resp = await client.post(url, json={"doc_type": "W2", "payer_name": "ACME"}, headers=admin.headers)
    assert resp.status_code == 409


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"doc_type": "W-2"},
        {"doc_type": "W2", "source": "prior_year"},
        {"doc_type": "W2", "firm_id": str(uuid.uuid4())},
    ],
)
async def test_create_expected_document_validation(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser, body
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    resp = await client.post(
        f"/api/engagements/{eng.engagement.id}/expected-documents", json=body, headers=admin.headers
    )
    assert resp.status_code == 422


async def test_waive_and_unwaive(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    row = await create_expected_document(
        db_session, admin.firm_id, engagement_id=eng.engagement.id, doc_type=DocType.W2,
        source=ExpectedDocumentSource.MANUAL,
    )
    resp = await client.patch(f"/api/expected-documents/{row.id}", json={"status": "waived"}, headers=admin.headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "waived"
    resp = await client.patch(f"/api/expected-documents/{row.id}", json={"status": "expected"}, headers=admin.headers)
    assert resp.json()["status"] == "expected"
    entries = [
        e for e in await list_audit_log(db_session, admin.firm_id)
        if e.action == "update_expected_document"
    ]
    assert [(e.before["status"], e.after["status"]) for e in entries] == [
        ("expected", "waived"),
        ("waived", "expected"),
    ]


@pytest.mark.parametrize("body", [{}, {"status": "received"}, {"status": "waived", "x": 1}])
async def test_patch_expected_document_validation(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser, body
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    row = await create_expected_document(
        db_session, admin.firm_id, engagement_id=eng.engagement.id, doc_type=DocType.W2,
        source=ExpectedDocumentSource.MANUAL,
    )
    resp = await client.patch(f"/api/expected-documents/{row.id}", json=body, headers=admin.headers)
    assert resp.status_code == 422


async def test_received_expected_document_cannot_be_waived(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    row = await create_expected_document(
        db_session, admin.firm_id, engagement_id=eng.engagement.id, doc_type=DocType.W2,
        source=ExpectedDocumentSource.MANUAL, status=ExpectedDocumentStatus.RECEIVED,
    )
    resp = await client.patch(f"/api/expected-documents/{row.id}", json={"status": "waived"}, headers=admin.headers)
    assert resp.status_code == 409


async def test_from_prior_year_copies_latest_earlier_engagement(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    older = await make_engagement(db_session, admin.firm_id, tax_year=2023)
    prior = await make_engagement(db_session, admin.firm_id, tax_year=2024, client=older.client)
    current = await make_engagement(db_session, admin.firm_id, tax_year=2025, client=older.client)
    await add_document(db_session, None, older, doc_type=DocType.FORM_1098, payer_name="Old Mortgage")
    await add_document(db_session, None, prior, doc_type=DocType.W2, payer_name="Acme")
    await add_document(db_session, None, prior, doc_type=DocType.W2, payer_name="acme")  # dup
    await add_document(db_session, None, prior, doc_type=DocType.FORM_1099_INT, payer_name="Bank")
    await add_document(db_session, None, prior, doc_type=DocType.OTHER, payer_name=None)
    await add_document(
        db_session, None, prior, doc_type=DocType.FORM_1099_DIV, payer_name="Gone",
        status=DocumentStatus.REJECTED,
    )
    url = f"/api/engagements/{current.engagement.id}/expected-documents"
    await client.post(url, json={"doc_type": "1099-INT", "payer_name": "Bank"}, headers=admin.headers)

    resp = await client.post(f"{url}/from-prior-year", headers=admin.headers)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert [(r["doc_type"], r["payer_name"], r["source"]) for r in body] == [
        ("W2", "Acme", "prior_year")
    ]
    # Re-running creates nothing new.
    again = await client.post(f"{url}/from-prior-year", headers=admin.headers)
    assert again.json() == []
    listed = await client.get(url, headers=admin.headers)
    assert len(listed.json()) == 2


async def test_from_prior_year_without_prior_engagement_404(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    resp = await client.post(
        f"/api/engagements/{eng.engagement.id}/expected-documents/from-prior-year",
        headers=admin.headers,
    )
    assert resp.status_code == 404


async def test_completed_engagement_expected_documents_read_only(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id, status=EngagementStatus.COMPLETE)
    row = await create_expected_document(
        db_session, admin.firm_id, engagement_id=eng.engagement.id, doc_type=DocType.W2,
        source=ExpectedDocumentSource.MANUAL,
    )
    url = f"/api/engagements/{eng.engagement.id}/expected-documents"
    h = admin.headers
    assert (await client.post(url, json={"doc_type": "W2", "payer_name": "X"}, headers=h)).status_code == 409
    assert (await client.patch(f"/api/expected-documents/{row.id}", json={"status": "waived"}, headers=h)).status_code == 409
    assert (await client.post(f"{url}/from-prior-year", headers=h)).status_code == 409
    assert (await client.get(url, headers=h)).status_code == 200


async def test_cross_firm_expected_document_routes_404(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser, other_firm_admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    row = await create_expected_document(
        db_session, admin.firm_id, engagement_id=eng.engagement.id, doc_type=DocType.W2,
        source=ExpectedDocumentSource.MANUAL,
    )
    url = f"/api/engagements/{eng.engagement.id}/expected-documents"
    h = other_firm_admin.headers
    assert (await client.get(url, headers=h)).status_code == 404
    assert (await client.post(url, json={"doc_type": "W2"}, headers=h)).status_code == 404
    assert (await client.patch(f"/api/expected-documents/{row.id}", json={"status": "waived"}, headers=h)).status_code == 404
    assert (await client.post(f"{url}/from-prior-year", headers=h)).status_code == 404
