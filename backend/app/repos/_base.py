from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def get_scoped[ModelT](
    session: AsyncSession, model: type[ModelT], firm_id: UUID, row_id: UUID
) -> ModelT | None:
    stmt = select(model).where(model.firm_id == firm_id, model.id == row_id)  # type: ignore[attr-defined]
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def list_scoped[ModelT](
    session: AsyncSession, model: type[ModelT], firm_id: UUID, **filters: Any
) -> Sequence[ModelT]:
    stmt = select(model).where(model.firm_id == firm_id)  # type: ignore[attr-defined]
    for key, value in filters.items():
        stmt = stmt.where(getattr(model, key) == value)
    result = await session.execute(stmt)
    return result.scalars().all()
