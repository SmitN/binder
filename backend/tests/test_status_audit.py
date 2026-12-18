"""Engagement status history in audit_log and LLM cost attribution: the data
behind the pilot metrics (time-to-review-ready, LLM cost per engagement)."""

import uuid

from app.models.enums import EngagementStatus
from app.repos.audit_log import list_audit_log
from app.repos.engagements import create_engagement, set_engagement_status
from app.repos.llm_calls import create_llm_call, list_llm_calls
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import AuthedUser, FirmFixture
from tests.intake_helpers import create_engagement as api_create_engagement
from tests.intake_helpers import make_pdf, upload_files


async def test_system_status_change_writes_audit_row(
    db_session: AsyncSession, two_firms: tuple[FirmFixture, FirmFixture]
) -> None:
    firm = two_firms[0]
    await set_engagement_status(
        db_session, firm.firm.id, firm.engagement.id, EngagementStatus.REVIEW
    )
    rows = [
        r
        for r in await list_audit_log(db_session, firm.firm.id)
        if r.action == "engagement_status_change"
    ]
    assert len(rows) == 1
    assert rows[0].user_id is None
    assert rows[0].before == {"status": "intake"}
    assert rows[0].after == {"status": "review", "trigger": "pipeline"}


async def test_no_audit_row_when_status_unchanged(
    db_session: AsyncSession, two_firms: tuple[FirmFixture, FirmFixture]
) -> None:
    firm = two_firms[0]
    await set_engagement_status(
        db_session, firm.firm.id, firm.engagement.id, EngagementStatus.INTAKE
    )
    assert not [
        r
        for r in await list_audit_log(db_session, firm.firm.id)
        if r.action == "engagement_status_change"
    ]


async def test_set_status_cross_firm_is_noop(
    db_session: AsyncSession, two_firms: tuple[FirmFixture, FirmFixture]
) -> None:
    firm_a, firm_b = two_firms
    assert (
        await set_engagement_status(
            db_session, firm_a.firm.id, firm_b.engagement.id, EngagementStatus.REVIEW
        )
        is None
    )
    assert firm_b.engagement.status == EngagementStatus.INTAKE


async def test_llm_call_records_engagement(
    db_session: AsyncSession, two_firms: tuple[FirmFixture, FirmFixture]
) -> None:
    firm = two_firms[0]
    other = await create_engagement(
        db_session, firm.firm.id, client_id=firm.client.id, tax_year=2024
    )
    for engagement_id in (firm.engagement.id, other.id, None):
        await create_llm_call(
            db_session,
            firm.firm.id,
            purpose="classify",
            model="fake",
            input_tokens=10,
            output_tokens=2,
            latency_ms=5,
            engagement_id=engagement_id,
        )
    calls = await list_llm_calls(db_session, firm.firm.id)
    assert sorted(str(c.engagement_id) for c in calls) == sorted(
        [str(firm.engagement.id), str(other.id), "None"]
    )
    assert all(isinstance(c.id, uuid.UUID) for c in calls)


async def test_upload_moves_engagement_to_processing_as_system_change(
    client: AsyncClient, admin: AuthedUser, db_session: AsyncSession
) -> None:
    engagement_id = await api_create_engagement(client, admin)
    await upload_files(client, admin, engagement_id, [("w2.pdf", make_pdf(1))])
    rows = [
        r
        for r in await list_audit_log(db_session, admin.firm_id)
        if r.action == "engagement_status_change"
    ]
    assert [(r.user_id, r.before, r.after) for r in rows] == [
        (None, {"status": "intake"}, {"status": "processing", "trigger": "upload"})
    ]
