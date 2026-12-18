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


# --- review-side queries (review engineer) -----------------------------------


async def delete_flags_referencing_fields(
    session: AsyncSession, firm_id: UUID, engagement_id: UUID, field_ids: Sequence[UUID]
) -> int:
    """Drops an engagement's flags that point at any of these fields (used when a
    doc_type change deletes the fields; validation recreates what still applies)."""
    targets = {str(field_id) for field_id in field_ids}
    if not targets:
        return 0
    flags = await list_scoped(session, Flag, firm_id, engagement_id=engagement_id)
    doomed = [flag for flag in flags if targets.intersection(flag.related_field_ids or [])]
    for flag in doomed:
        await session.delete(flag)
    await session.flush()
    return len(doomed)


# --- pipeline (AI-pipeline engineer) -----------------------------------------


async def delete_flag(session: AsyncSession, firm_id: UUID, flag_id: UUID) -> None:
    flag = await get_scoped(session, Flag, firm_id, flag_id)
    if flag is not None:
        await session.delete(flag)
        await session.flush()
