"""Cross-cutting request guards shared by several routers."""

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.engagement import Engagement
from app.models.enums import EngagementStatus
from app.repos.engagements import get_engagement


async def require_editable_engagement(
    session: AsyncSession, firm_id: UUID, engagement_id: UUID
) -> Engagement:
    """404 if the engagement isn't this firm's; 409 if it's complete.

    Every route that changes anything under an engagement (uploads, pages,
    documents, fields, flags, expected documents) calls this first. Completed
    engagements are read-only until an admin reopens them (complete -> review)."""
    engagement = await get_engagement(session, firm_id, engagement_id)
    if engagement is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "engagement not found")
    if engagement.status == EngagementStatus.COMPLETE:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "engagement is complete; an admin must reopen it first"
        )
    return engagement
