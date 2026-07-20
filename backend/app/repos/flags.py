from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import FlagSeverity
from app.models.flag import Flag
from app.repos._base import get_scoped, list_scoped


async def create_flag(
    session: AsyncSession,
    firm_id: UUID,
    *,
    engagement_id: UUID,
    rule_key: str,
    severity: FlagSeverity,
    message: str,
    related_field_ids: list[str] | None = None,
) -> Flag:
    flag = Flag(
        firm_id=firm_id,
        engagement_id=engagement_id,
        rule_key=rule_key,
        severity=severity,
        message=message,
        related_field_ids=related_field_ids if related_field_ids is not None else [],
    )
    session.add(flag)
    await session.flush()
    return flag


async def get_flag(session: AsyncSession, firm_id: UUID, flag_id: UUID) -> Flag | None:
    return await get_scoped(session, Flag, firm_id, flag_id)


async def list_flags_by_engagement(
    session: AsyncSession, firm_id: UUID, engagement_id: UUID
) -> Sequence[Flag]:
    return await list_scoped(session, Flag, firm_id, engagement_id=engagement_id)
