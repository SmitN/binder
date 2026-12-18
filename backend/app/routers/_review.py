"""Lookups shared by the review routers: every one is firm_id-scoped and turns a
missing (or other-firm) row into a 404."""

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document import Document
from app.models.engagement import Engagement
from app.models.field import Field
from app.repos.documents import get_document
from app.repos.engagements import get_engagement
from app.repos.fields import get_field


async def engagement_or_404(session: AsyncSession, firm_id: UUID, engagement_id: UUID) -> Engagement:
    engagement = await get_engagement(session, firm_id, engagement_id)
    if engagement is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "engagement not found")
    return engagement


async def document_or_404(session: AsyncSession, firm_id: UUID, document_id: UUID) -> Document:
    document = await get_document(session, firm_id, document_id)
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "document not found")
    return document


async def field_or_404(session: AsyncSession, firm_id: UUID, field_id: UUID) -> Field:
    field = await get_field(session, firm_id, field_id)
    if field is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "field not found")
    return field
