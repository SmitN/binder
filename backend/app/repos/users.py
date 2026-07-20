from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import UserRole
from app.models.user import User
from app.repos._base import get_scoped, list_scoped


async def create_user(
    session: AsyncSession, firm_id: UUID, *, email: str, password_hash: str, role: UserRole
) -> User:
    user = User(firm_id=firm_id, email=email, password_hash=password_hash, role=role)
    session.add(user)
    await session.flush()
    return user


async def get_user(session: AsyncSession, firm_id: UUID, user_id: UUID) -> User | None:
    return await get_scoped(session, User, firm_id, user_id)


async def list_users(session: AsyncSession, firm_id: UUID) -> Sequence[User]:
    return await list_scoped(session, User, firm_id)


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    # Deliberately not firm_id-scoped: this is the credential-resolution entrypoint
    # for login, where firm_id isn't known yet — it's discovered FROM this lookup,
    # not filtered by it. email is globally unique (see User model), so this is safe.
    # Every other query in this module — and everywhere else in app/repos/ — must
    # take firm_id first; this is the one deliberate, narrow exception.
    result = await session.execute(select(User).where(User.email == email))
    return result.scalar_one_or_none()


async def bump_token_version(session: AsyncSession, firm_id: UUID, user_id: UUID) -> User | None:
    """Invalidates every outstanding refresh token for this user at once. Firm_id
    scoped like everything else: a caller can never bump a user outside their firm,
    it just resolves to None (404 at the route layer, same as any other cross-firm
    lookup)."""
    user = await get_scoped(session, User, firm_id, user_id)
    if user is None:
        return None
    user.token_version += 1
    await session.flush()
    return user
