from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import UserRole
from app.models.invite import Invite
from app.repos._base import get_scoped


async def create_invite(
    session: AsyncSession,
    firm_id: UUID,
    *,
    email: str,
    role: UserRole,
    token_hash: str,
    invited_by: UUID,
    expires_at: datetime,
) -> Invite:
    invite = Invite(
        firm_id=firm_id,
        email=email,
        role=role,
        token_hash=token_hash,
        invited_by=invited_by,
        expires_at=expires_at,
    )
    session.add(invite)
    await session.flush()
    return invite


async def get_invite(session: AsyncSession, firm_id: UUID, invite_id: UUID) -> Invite | None:
    return await get_scoped(session, Invite, firm_id, invite_id)


async def get_invite_by_token_hash(session: AsyncSession, token_hash: str) -> Invite | None:
    # Not firm_id-scoped, for the same reason as get_user_by_email: the raw invite
    # token is all the caller has at accept-invite time, and firm_id is discovered
    # from the invite it resolves to, not filtered by it. token_hash is unique.
    result = await session.execute(select(Invite).where(Invite.token_hash == token_hash))
    return result.scalar_one_or_none()


async def mark_invite_accepted(
    session: AsyncSession, firm_id: UUID, invite_id: UUID, *, accepted_at: datetime
) -> None:
    invite = await get_scoped(session, Invite, firm_id, invite_id)
    if invite is None:
        return
    invite.accepted_at = accepted_at
    await session.flush()
