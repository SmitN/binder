import uuid
from datetime import UTC, datetime

import pytest
from app.models.document import Document
from app.models.enums import (
    DocType,
    DocumentStatus,
    EngagementStatus,
    ExpectedDocumentSource,
    FlagSeverity,
)
from app.models.expected_document import ExpectedDocument
from app.models.field import Field
from app.models.flag import Flag
from app.repos.audit_log import list_audit_log
from app.repos.engagements import set_engagement_status
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import AuthedUser
from tests.intake_helpers import create_client, create_engagement, make_preparer

# --- clients -------------------------------------------------------------------


async def test_create_and_get_client(client: AsyncClient, admin: AuthedUser) -> None:
    resp = await client.post(
        "/api/clients",
        json={"display_name": "  Jane Roe ", "external_ref": "C-17", "ssn_last4": "1234"},
        headers=admin.headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body == {
        "id": body["id"],
        "display_name": "Jane Roe",
        "external_ref": "C-17",
        "ssn_last4": "1234",
    }

    resp = await client.get(f"/api/clients/{body['id']}", headers=admin.headers)
    assert resp.status_code == 200
    assert resp.json() == body


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"display_name": ""},
        {"display_name": "X", "ssn_last4": "123"},
        {"display_name": "X", "ssn_last4": "12345"},
        {"display_name": "X", "ssn_last4": "12a4"},
        {"display_name": "X", "firm_id": str(uuid.uuid4())},
    ],
)
async def test_create_client_validation(
    client: AsyncClient, admin: AuthedUser, payload: dict
) -> None:
    resp = await client.post("/api/clients", json=payload, headers=admin.headers)
    assert resp.status_code == 422


async def test_clients_require_auth(client: AsyncClient) -> None:
    assert (await client.get("/api/clients")).status_code == 401


async def test_list_clients_sorted_and_firm_scoped(
    client: AsyncClient, admin: AuthedUser, other_firm_admin: AuthedUser
) -> None:
    for name in ("Zed", "Amy", "Mo"):
        await create_client(client, admin, name)
    await create_client(client, other_firm_admin, "Other")

    resp = await client.get("/api/clients", headers=admin.headers)
    assert [c["display_name"] for c in resp.json()] == ["Amy", "Mo", "Zed"]


async def test_patch_client(client: AsyncClient, admin: AuthedUser) -> None:
    resp = await client.post(
        "/api/clients", json={"display_name": "A", "ssn_last4": "1111"}, headers=admin.headers
    )
    client_id = resp.json()["id"]

    resp = await client.patch(
        f"/api/clients/{client_id}",
        json={"display_name": "B", "ssn_last4": None},
        headers=admin.headers,
    )
    assert resp.status_code == 200
    assert resp.json()["display_name"] == "B"
    assert resp.json()["ssn_last4"] is None

    for bad in ({"display_name": None}, {"ssn_last4": "1"}, {"firm_id": str(uuid.uuid4())}):
        resp = await client.patch(f"/api/clients/{client_id}", json=bad, headers=admin.headers)
        assert resp.status_code == 422, bad


# --- engagements ---------------------------------------------------------------


async def test_create_engagement(client: AsyncClient, admin: AuthedUser) -> None:
    client_id = await create_client(client, admin, "Pat")
    resp = await client.post(
        f"/api/clients/{client_id}/engagements", json={"tax_year": 2025}, headers=admin.headers
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["client_id"] == client_id
    assert body["client_display_name"] == "Pat"
    assert body["tax_year"] == 2025
    assert body["status"] == "intake"

    dup = await client.post(
        f"/api/clients/{client_id}/engagements", json={"tax_year": 2025}, headers=admin.headers
    )
    assert dup.status_code == 409


@pytest.mark.parametrize("year", [1999, datetime.now(UTC).year + 2])
async def test_engagement_tax_year_range(client: AsyncClient, admin: AuthedUser, year: int) -> None:
    client_id = await create_client(client, admin)
    resp = await client.post(
        f"/api/clients/{client_id}/engagements", json={"tax_year": year}, headers=admin.headers
    )
    assert resp.status_code == 422


async def test_list_engagements_filters(
    client: AsyncClient, admin: AuthedUser, db_session: AsyncSession
) -> None:
    client_a = await create_client(client, admin, "A")
    client_b = await create_client(client, admin, "B")
    ids = {}
    for cid, year in ((client_a, 2023), (client_a, 2024), (client_b, 2024)):
        resp = await client.post(
            f"/api/clients/{cid}/engagements", json={"tax_year": year}, headers=admin.headers
        )
        ids[(cid, year)] = resp.json()["id"]
    await set_engagement_status(
        db_session, admin.firm_id, uuid.UUID(ids[(client_b, 2024)]), EngagementStatus.REVIEW
    )

    resp = await client.get("/api/engagements", headers=admin.headers)
    assert [(e["client_display_name"], e["tax_year"]) for e in resp.json()] == [
        ("A", 2024),
        ("B", 2024),
        ("A", 2023),
    ]
    resp = await client.get(f"/api/engagements?client_id={client_a}", headers=admin.headers)
    assert {e["tax_year"] for e in resp.json()} == {2023, 2024}
    resp = await client.get("/api/engagements?status=review", headers=admin.headers)
    assert [e["id"] for e in resp.json()] == [ids[(client_b, 2024)]]
    resp = await client.get("/api/engagements?status=bogus", headers=admin.headers)
    assert resp.status_code == 422


async def _seed_review_data(
    session: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID
) -> tuple[Document, Flag]:
    from app.models.enums import UploadedBy
    from app.models.page import Page
    from app.models.upload import Upload

    upload = Upload(
        firm_id=firm_id,
        engagement_id=engagement_id,
        uploaded_by=UploadedBy.USER,
        original_filename="x.pdf",
        s3_key="k",
        mime="application/pdf",
    )
    session.add(upload)
    await session.flush()
    page = Page(firm_id=firm_id, upload_id=upload.id, page_number=1, s3_image_key="p")
    session.add(page)
    await session.flush()
    verified = Document(
        firm_id=firm_id,
        engagement_id=engagement_id,
        doc_type=DocType.W2,
        status=DocumentStatus.VERIFIED,
    )
    pending = Document(firm_id=firm_id, engagement_id=engagement_id, doc_type=DocType.FORM_1099_INT)
    rejected = Document(
        firm_id=firm_id,
        engagement_id=engagement_id,
        doc_type=DocType.OTHER,
        status=DocumentStatus.REJECTED,
    )
    session.add_all([verified, pending, rejected])
    await session.flush()
    session.add_all(
        [
            Field(
                firm_id=firm_id,
                document_id=verified.id,
                field_key="wages",
                value_raw="1",
                confidence=1,
                source_page_id=page.id,
                verified_at=datetime.now(UTC),
            ),
            Field(
                firm_id=firm_id,
                document_id=pending.id,
                field_key="interest",
                value_raw="2",
                confidence=1,
                source_page_id=page.id,
            ),
            Field(
                firm_id=firm_id,
                document_id=rejected.id,
                field_key="x",
                value_raw="3",
                confidence=1,
                source_page_id=page.id,
            ),
        ]
    )
    error_flag = Flag(
        firm_id=firm_id,
        engagement_id=engagement_id,
        rule_key="r1",
        severity=FlagSeverity.ERROR,
        message="m",
    )
    session.add_all(
        [
            error_flag,
            Flag(
                firm_id=firm_id,
                engagement_id=engagement_id,
                rule_key="r2",
                severity=FlagSeverity.WARN,
                message="m",
            ),
            ExpectedDocument(
                firm_id=firm_id,
                engagement_id=engagement_id,
                doc_type=DocType.FORM_1098,
                source=ExpectedDocumentSource.MANUAL,
            ),
        ]
    )
    await session.flush()
    return pending, error_flag


async def test_engagement_detail_counts(
    client: AsyncClient, admin: AuthedUser, db_session: AsyncSession
) -> None:
    engagement_id = await create_engagement(client, admin)
    await _seed_review_data(db_session, admin.firm_id, uuid.UUID(engagement_id))

    resp = await client.get(f"/api/engagements/{engagement_id}", headers=admin.headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == engagement_id
    assert body["client_display_name"] == "Pat Doe"
    assert body["counts"] == {
        "uploads": 1,
        "uploads_needing_attention": 0,
        "pages": 1,
        "documents": 2,
        "documents_verified": 1,
        "fields": 2,
        "fields_verified": 1,
        "open_flags": 2,
        "open_error_flags": 1,
        "expected_missing": 1,
    }


async def test_complete_requires_verified_docs_and_resolved_errors(
    client: AsyncClient, admin: AuthedUser, db_session: AsyncSession
) -> None:
    engagement_id = await create_engagement(client, admin)
    eng = uuid.UUID(engagement_id)
    pending, error_flag = await _seed_review_data(db_session, admin.firm_id, eng)
    await set_engagement_status(db_session, admin.firm_id, eng, EngagementStatus.REVIEW)
    url = f"/api/engagements/{engagement_id}"

    resp = await client.patch(url, json={"status": "complete"}, headers=admin.headers)
    assert resp.status_code == 409
    assert "verified" in resp.json()["detail"]

    pending.status = DocumentStatus.VERIFIED
    await db_session.flush()
    resp = await client.patch(url, json={"status": "complete"}, headers=admin.headers)
    assert resp.status_code == 409
    assert "error flag" in resp.json()["detail"]

    error_flag.resolved_by = admin.user_id
    error_flag.resolution_note = "ok"
    await db_session.flush()
    resp = await client.patch(url, json={"status": "complete"}, headers=admin.headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "complete"

    entries = [
        e
        for e in await list_audit_log(db_session, admin.firm_id)
        if e.action == "engagement_status_change" and e.user_id is not None
    ]
    assert len(entries) == 1
    assert entries[0].entity_id == eng
    assert entries[0].before == {"status": "review"}
    assert entries[0].after == {"status": "complete", "trigger": "manual"}
    assert entries[0].user_id == admin.user_id


async def test_preparer_can_complete_but_only_admin_can_reopen(
    client: AsyncClient, admin: AuthedUser, db_session: AsyncSession
) -> None:
    preparer = await make_preparer(client, admin)
    engagement_id = await create_engagement(client, admin)
    eng = uuid.UUID(engagement_id)
    await set_engagement_status(db_session, admin.firm_id, eng, EngagementStatus.REVIEW)
    url = f"/api/engagements/{engagement_id}"

    resp = await client.patch(url, json={"status": "complete"}, headers=preparer.headers)
    assert resp.status_code == 200

    resp = await client.patch(url, json={"status": "review"}, headers=preparer.headers)
    assert resp.status_code == 403
    resp = await client.patch(url, json={"status": "review"}, headers=admin.headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "review"


@pytest.mark.parametrize(
    ("current", "target", "code"),
    [
        (EngagementStatus.INTAKE, "complete", 409),
        (EngagementStatus.PROCESSING, "complete", 409),
        (EngagementStatus.PROCESSING, "review", 409),
        (EngagementStatus.INTAKE, "review", 409),
        (EngagementStatus.REVIEW, "processing", 422),
        (EngagementStatus.REVIEW, "intake", 422),
    ],
)
async def test_other_manual_transitions_rejected(
    client: AsyncClient,
    admin: AuthedUser,
    db_session: AsyncSession,
    current: EngagementStatus,
    target: str,
    code: int,
) -> None:
    engagement_id = await create_engagement(client, admin)
    await set_engagement_status(db_session, admin.firm_id, uuid.UUID(engagement_id), current)
    resp = await client.patch(
        f"/api/engagements/{engagement_id}", json={"status": target}, headers=admin.headers
    )
    assert resp.status_code == code


# --- cross-firm ----------------------------------------------------------------


async def test_cross_firm_client_and_engagement_routes_404(
    client: AsyncClient, admin: AuthedUser, other_firm_admin: AuthedUser
) -> None:
    client_id = await create_client(client, admin)
    engagement_id = await create_engagement(client, admin)
    h = other_firm_admin.headers

    assert (await client.get(f"/api/clients/{client_id}", headers=h)).status_code == 404
    assert (
        await client.patch(f"/api/clients/{client_id}", json={"display_name": "x"}, headers=h)
    ).status_code == 404
    assert (
        await client.post(
            f"/api/clients/{client_id}/engagements", json={"tax_year": 2024}, headers=h
        )
    ).status_code == 404
    assert (await client.get(f"/api/engagements/{engagement_id}", headers=h)).status_code == 404
    assert (
        await client.patch(
            f"/api/engagements/{engagement_id}", json={"status": "complete"}, headers=h
        )
    ).status_code == 404
    assert (await client.get("/api/engagements", headers=h)).json() == []
    assert (await client.get(f"/api/engagements?client_id={client_id}", headers=h)).json() == []
    assert (await client.get("/api/clients", headers=h)).json() == []
