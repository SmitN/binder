"""Flag routes: list an engagement's flags, resolve one with a note."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.dependencies import CurrentUser, current_user
from app.models.enums import FlagSeverity
from app.models.flag import Flag
from app.repos.audit_log import create_audit_log_entry
from app.repos.flags import get_flag, list_flags_by_engagement
from app.routers._review import engagement_or_404
from app.schemas.flags import FlagOut, FlagResolve
from app.services.guards import require_editable_engagement
from app.services.review import flag_snapshot, is_open

router = APIRouter(tags=["flags"])

_SEVERITY_ORDER = {FlagSeverity.ERROR: 0, FlagSeverity.WARN: 1, FlagSeverity.INFO: 2}


def flag_out(flag: Flag) -> FlagOut:
    return FlagOut(
        id=flag.id,
        engagement_id=flag.engagement_id,
        rule_key=flag.rule_key,
        severity=flag.severity,
        message=flag.message,
        related_field_ids=[UUID(field_id) for field_id in flag.related_field_ids or []],
        document_id=flag.document_id,
        resolved_by=flag.resolved_by,
        resolution_note=flag.resolution_note,
    )


def sort_flags(flags: list[Flag]) -> list[Flag]:
    return sorted(
        flags, key=lambda f: (not is_open(f), _SEVERITY_ORDER[f.severity], f.rule_key, str(f.id))
    )


@router.get("/engagements/{engagement_id}/flags", response_model=list[FlagOut])
async def list_flags(
    engagement_id: UUID,
    include_resolved: bool = Query(default=False),
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> list[FlagOut]:
    await engagement_or_404(session, user.firm_id, engagement_id)
    flags = list(await list_flags_by_engagement(session, user.firm_id, engagement_id))
    if not include_resolved:
        flags = [flag for flag in flags if is_open(flag)]
    return [flag_out(flag) for flag in sort_flags(flags)]


@router.post("/flags/{flag_id}/resolve", response_model=FlagOut)
async def resolve_flag(
    flag_id: UUID,
    body: FlagResolve,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> FlagOut:
    flag = await get_flag(session, user.firm_id, flag_id)
    if flag is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "flag not found")
    await require_editable_engagement(session, user.firm_id, flag.engagement_id)
    if not is_open(flag):
        raise HTTPException(status.HTTP_409_CONFLICT, "flag is already resolved")

    before = flag_snapshot(flag)
    flag.resolved_by = user.user_id
    flag.resolution_note = body.resolution_note
    await session.flush()
    await create_audit_log_entry(
        session,
        user.firm_id,
        user_id=user.user_id,
        action="resolve_flag",
        entity_type="flag",
        entity_id=flag.id,
        before=before,
        after=flag_snapshot(flag),
    )
    await session.commit()
    return flag_out(flag)
