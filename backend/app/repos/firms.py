from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.firm import Firm


async def get_firm(session: AsyncSession, firm_id: UUID) -> Firm | None:
    result = await session.execute(select(Firm).where(Firm.id == firm_id))
    return result.scalar_one_or_none()


async def create_firm(session: AsyncSession, *, name: str) -> Firm:
    firm = Firm(name=name)
    session.add(firm)
    await session.flush()
    return firm
