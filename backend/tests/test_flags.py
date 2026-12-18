"""Flag list + resolve routes."""

import uuid

import pytest
from app.models.enums import EngagementStatus, FlagSeverity
from app.repos.audit_log import list_audit_log
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import AuthedUser
from tests.review_support import W2_FIELDS, add_document, add_flag, make_engagement


async def test_list_flags_open_only_by_default_sorted_by_severity(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    _, rows = await add_document(db_session, None, eng, fields=W2_FIELDS)
    info = await add_flag(db_session, eng, severity=FlagSeverity.INFO, rule_key="a")
    error = await add_flag(db_session, eng, severity=FlagSeverity.ERROR, rule_key="b", related=rows[:2])
    resolved = await add_flag(db_session, eng, rule_key="c", resolved_by=admin.user_id)

    resp = await client.get(f"/api/engagements/{eng.engagement.id}/flags", headers=admin.headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [f["id"] for f in body] == [str(error.id), str(info.id)]
    assert body[0]["related_field_ids"] == [str(r.id) for r in rows[:2]]
    assert body[0]["severity"] == "error"

    resp = await client.get(
        f"/api/engagements/{eng.engagement.id}/flags?include_resolved=true", headers=admin.headers
    )
    assert [f["id"] for f in resp.json()] == [str(error.id), str(info.id), str(resolved.id)]


async def test_resolve_flag(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    flag = await add_flag(db_session, eng)
    resp = await client.post(
        f"/api/flags/{flag.id}/resolve",
        json={"resolution_note": "  Box 12 code DD explains it  "},
        headers=admin.headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["resolved_by"] == str(admin.user_id)
    assert body["resolution_note"] == "Box 12 code DD explains it"
    entries = [e for e in await list_audit_log(db_session, admin.firm_id) if e.action == "resolve_flag"]
    assert len(entries) == 1
    assert entries[0].entity_id == flag.id
    assert entries[0].before["resolved_by"] is None
    assert entries[0].after["resolution_note"] == "Box 12 code DD explains it"

    again = await client.post(
        f"/api/flags/{flag.id}/resolve", json={"resolution_note": "again"}, headers=admin.headers
    )
    assert again.status_code == 409


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"resolution_note": ""},
        {"resolution_note": "   "},
        {"resolution_note": "x" * 2001},
        {"resolution_note": "ok", "resolved_by": str(uuid.uuid4())},
    ],
)
async def test_resolve_flag_validation(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser, body
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    flag = await add_flag(db_session, eng)
    resp = await client.post(f"/api/flags/{flag.id}/resolve", json=body, headers=admin.headers)
    assert resp.status_code == 422


async def test_resolve_flag_on_completed_engagement_is_409(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id, status=EngagementStatus.COMPLETE)
    flag = await add_flag(db_session, eng)
    resp = await client.post(
        f"/api/flags/{flag.id}/resolve", json={"resolution_note": "ok"}, headers=admin.headers
    )
    assert resp.status_code == 409


async def test_cross_firm_flag_routes_404(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser, other_firm_admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    flag = await add_flag(db_session, eng)
    h = other_firm_admin.headers
    resp = await client.get(f"/api/engagements/{eng.engagement.id}/flags", headers=h)
    assert resp.status_code == 404
    resp = await client.post(f"/api/flags/{flag.id}/resolve", json={"resolution_note": "x"}, headers=h)
    assert resp.status_code == 404
    await db_session.refresh(flag)
    assert flag.resolved_by is None


async def test_unknown_flag_404(client: AsyncClient, admin: AuthedUser) -> None:
    resp = await client.post(
        f"/api/flags/{uuid.uuid4()}/resolve", json={"resolution_note": "x"}, headers=admin.headers
    )
    assert resp.status_code == 404
