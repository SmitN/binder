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


async def get_firm_by_name(session: AsyncSession, name: str) -> Firm | None:
    """Oldest firm with this exact name. Only for tooling (demo seed, eval runs):
    firm names aren't unique and never identify a tenant in request handling."""
    result = await session.execute(
        select(Firm).where(Firm.name == name).order_by(Firm.created_at).limit(1)
    )
    return result.scalar_one_or_none()
