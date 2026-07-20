from collections.abc import Sequence
from uuid import UUID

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
