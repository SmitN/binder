from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.engagement import Engagement
from app.models.enums import EngagementStatus
from app.repos._base import get_scoped, list_scoped


async def create_engagement(
    session: AsyncSession,
    firm_id: UUID,
    *,
    client_id: UUID,
    tax_year: int,
    status: EngagementStatus = EngagementStatus.INTAKE,
) -> Engagement:
    engagement = Engagement(firm_id=firm_id, client_id=client_id, tax_year=tax_year, status=status)
    session.add(engagement)
    await session.flush()
    return engagement


async def get_engagement(
    session: AsyncSession, firm_id: UUID, engagement_id: UUID
) -> Engagement | None:
    return await get_scoped(session, Engagement, firm_id, engagement_id)


async def list_engagements_by_client(
    session: AsyncSession, firm_id: UUID, client_id: UUID
) -> Sequence[Engagement]:
    return await list_scoped(session, Engagement, firm_id, client_id=client_id)
