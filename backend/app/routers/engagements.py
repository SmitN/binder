"""Engagements: list, detail with counts, and status changes. See docs/ARCHITECTURE.md."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.dependencies import CurrentUser, current_user
from app.models.enums import EngagementStatus, UserRole
from app.repos.audit_log import create_audit_log_entry
from app.repos.engagements import (
    EngagementRow,
    count_open_error_flags,
    count_unverified_documents,
    engagement_counts,
    get_engagement_row,
    list_engagement_rows,
)
from app.schemas.engagements import (
    EngagementCountsOut,
    EngagementDetail,
    EngagementOut,
    EngagementUpdate,
)

router = APIRouter(tags=["engagements"])


def engagement_out(row: EngagementRow) -> EngagementOut:
    return EngagementOut(
        id=row.engagement.id,
        client_id=row.engagement.client_id,
        client_display_name=row.client_display_name,
        tax_year=row.engagement.tax_year,
        status=row.engagement.status,
    )


async def _row_or_404(
    session: AsyncSession, user: CurrentUser, engagement_id: UUID
) -> EngagementRow:
    row = await get_engagement_row(session, user.firm_id, engagement_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "engagement not found")
    return row


@router.get("/engagements", response_model=list[EngagementOut])
async def list_engagements_route(
    client_id: UUID | None = None,
    status_filter: Annotated[EngagementStatus | None, Query(alias="status")] = None,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> list[EngagementOut]:
    rows = await list_engagement_rows(
        session, user.firm_id, client_id=client_id, status=status_filter
    )
    return [engagement_out(row) for row in rows]


@router.get("/engagements/{engagement_id}", response_model=EngagementDetail)
async def get_engagement_route(
    engagement_id: UUID,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> EngagementDetail:
    row = await _row_or_404(session, user, engagement_id)
    counts = await engagement_counts(session, user.firm_id, engagement_id)
    return EngagementDetail(
        **engagement_out(row).model_dump(),
        counts=EngagementCountsOut.model_validate(counts),
    )


async def _completion_blocker(
    session: AsyncSession, user: CurrentUser, engagement_id: UUID
) -> str | None:
    if await count_unverified_documents(session, user.firm_id, engagement_id):
        return "every non-rejected document must be verified"
    if await count_open_error_flags(session, user.firm_id, engagement_id):
        return "every error flag must be resolved"
    return None


@router.patch("/engagements/{engagement_id}", response_model=EngagementOut)
async def update_engagement_route(
    engagement_id: UUID,
    body: EngagementUpdate,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> EngagementOut:
    """Manual transitions: review -> complete (any role, once everything is verified
    and no error flag is open) and complete -> review (admin only). Every other
    status change is driven by the pipeline, so it's a 409 here."""
    row = await _row_or_404(session, user, engagement_id)
    engagement = row.engagement
    before = engagement.status
    if body.status == before:
        return engagement_out(row)

    if before is EngagementStatus.REVIEW and body.status is EngagementStatus.COMPLETE:
        blocker = await _completion_blocker(session, user, engagement_id)
        if blocker is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, blocker)
    elif before is EngagementStatus.COMPLETE and body.status is EngagementStatus.REVIEW:
        if user.role is not UserRole.ADMIN:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "only an admin can reopen an engagement")
    else:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"cannot move an engagement from {before} to {body.status}"
        )

    engagement.status = body.status
    await create_audit_log_entry(
        session,
        user.firm_id,
        user_id=user.user_id,
        action="engagement_status_change",
        entity_type="engagement",
        entity_id=engagement.id,
        before={"status": before.value},
        after={"status": body.status.value},
    )
    await session.commit()
    return engagement_out(row)
