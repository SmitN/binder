from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.client import Client
from app.repos._base import get_scoped


async def create_client(
    session: AsyncSession,
    firm_id: UUID,
    *,
    display_name: str,
    external_ref: str | None = None,
    ssn_last4: str | None = None,
) -> Client:
    client = Client(
        firm_id=firm_id,
        display_name=display_name,
        external_ref=external_ref,
        ssn_last4=ssn_last4,
    )
    session.add(client)
    await session.flush()
    return client


async def get_client(session: AsyncSession, firm_id: UUID, client_id: UUID) -> Client | None:
    return await get_scoped(session, Client, firm_id, client_id)


async def list_clients(session: AsyncSession, firm_id: UUID) -> Sequence[Client]:
    stmt = select(Client).where(Client.firm_id == firm_id).order_by(Client.display_name, Client.id)
    return (await session.execute(stmt)).scalars().all()
