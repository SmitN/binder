from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.client import Client
from app.models.document import Document
from app.models.engagement import Engagement
from app.models.enums import (
    DocumentStatus,
    EngagementStatus,
    ExpectedDocumentStatus,
    FlagSeverity,
    UploadStatus,
)
from app.models.expected_document import ExpectedDocument
from app.models.field import Field
from app.models.flag import Flag
from app.models.page import Page
from app.models.upload import Upload
from app.repos._base import get_scoped, list_scoped
from app.repos.audit_log import create_audit_log_entry


@dataclass(frozen=True)
class EngagementRow:
    engagement: Engagement
    client_display_name: str


@dataclass(frozen=True)
class EngagementCounts:
    uploads: int
    uploads_needing_attention: int
    pages: int
    documents: int
    documents_verified: int
    fields: int
    fields_verified: int
    open_flags: int
    open_error_flags: int
    expected_missing: int


async def create_engagement(
    session: AsyncSession,
    firm_id: UUID,
    *,
    client_id: UUID,
    tax_year: int,
    status: EngagementStatus = EngagementStatus.INTAKE,
) -> Engagement:
    engagement = Engagement(firm_id=firm_id, client_id=client_id, tax_year=tax_year, status=status)
    session.add(engagement)
    await session.flush()
    return engagement


async def get_engagement(
    session: AsyncSession, firm_id: UUID, engagement_id: UUID
) -> Engagement | None:
    return await get_scoped(session, Engagement, firm_id, engagement_id)


async def list_engagements_by_client(
    session: AsyncSession, firm_id: UUID, client_id: UUID
) -> Sequence[Engagement]:
    return await list_scoped(session, Engagement, firm_id, client_id=client_id)


async def find_engagement_for_year(
    session: AsyncSession, firm_id: UUID, client_id: UUID, tax_year: int
) -> Engagement | None:
    stmt = select(Engagement).where(
        Engagement.firm_id == firm_id,
        Engagement.client_id == client_id,
        Engagement.tax_year == tax_year,
    )
    return (await session.execute(stmt)).scalars().first()


def _with_client_name(firm_id: UUID) -> Select[Engagement, str]:
    return (
        select(Engagement, Client.display_name)
        .join(Client, Client.id == Engagement.client_id)
        .where(Engagement.firm_id == firm_id, Client.firm_id == firm_id)
    )


async def get_engagement_row(
    session: AsyncSession, firm_id: UUID, engagement_id: UUID
) -> EngagementRow | None:
    stmt = _with_client_name(firm_id).where(Engagement.id == engagement_id)
    row = (await session.execute(stmt)).first()
    return EngagementRow(row[0], row[1]) if row is not None else None


async def list_engagement_rows(
    session: AsyncSession,
    firm_id: UUID,
    *,
    client_id: UUID | None = None,
    status: EngagementStatus | None = None,
) -> list[EngagementRow]:
    # Preparers think in tax years: newest year first, then client name.
    stmt = _with_client_name(firm_id).order_by(
        Engagement.tax_year.desc(), Client.display_name, Engagement.created_at.desc()
    )
    if client_id is not None:
        stmt = stmt.where(Engagement.client_id == client_id)
    if status is not None:
        stmt = stmt.where(Engagement.status == status)
    return [EngagementRow(row[0], row[1]) for row in (await session.execute(stmt)).all()]


async def change_engagement_status(
    session: AsyncSession,
    engagement: Engagement,
    status: EngagementStatus,
    *,
    user_id: UUID | None,
    trigger: str,
) -> bool:
    """The only way an engagement's status changes. Writes an audit_log row for
    every real change, so status history (e.g. time from first upload to
    review-ready) can be read from audit_log. ``user_id=None`` marks a system
    transition; ``trigger`` says what caused it (e.g. "upload", "pipeline",
    "manual"). Returns False when the status was already ``status``."""
    before = engagement.status
    if before == status:
        return False
    engagement.status = status
    await create_audit_log_entry(
        session,
        engagement.firm_id,
        user_id=user_id,
        action="engagement_status_change",
        entity_type="engagement",
        entity_id=engagement.id,
        before={"status": before.value},
        after={"status": status.value, "trigger": trigger},
    )
    return True


async def set_engagement_status(
    session: AsyncSession,
    firm_id: UUID,
    engagement_id: UUID,
    status: EngagementStatus,
    *,
    user_id: UUID | None = None,
    trigger: str = "pipeline",
) -> Engagement | None:
    engagement = await get_scoped(session, Engagement, firm_id, engagement_id)
    if engagement is None:
        return None
    await change_engagement_status(session, engagement, status, user_id=user_id, trigger=trigger)
    await session.flush()
    return engagement


async def _count(session: AsyncSession, stmt: Select[int]) -> int:
    return int((await session.execute(stmt)).scalar_one())


async def count_unverified_documents(
    session: AsyncSession, firm_id: UUID, engagement_id: UUID
) -> int:
    """Non-rejected documents not yet verified (blocks `complete`)."""
    return await _count(
        session,
        select(func.count()).where(
            Document.firm_id == firm_id,
            Document.engagement_id == engagement_id,
            Document.status.not_in([DocumentStatus.VERIFIED, DocumentStatus.REJECTED]),
        ),
    )


async def count_open_error_flags(session: AsyncSession, firm_id: UUID, engagement_id: UUID) -> int:
    return await _count(
        session,
        select(func.count()).where(
            Flag.firm_id == firm_id,
            Flag.engagement_id == engagement_id,
            Flag.severity == FlagSeverity.ERROR,
            Flag.resolved_by.is_(None),
        ),
    )


async def engagement_counts(
    session: AsyncSession, firm_id: UUID, engagement_id: UUID
) -> EngagementCounts:
    """Dashboard counts. Documents and fields exclude rejected documents, matching the
    `complete` rule (rejected documents don't need verifying)."""
    live_docs = (Document.firm_id == firm_id) & (Document.engagement_id == engagement_id)
    live_docs = live_docs & (Document.status != DocumentStatus.REJECTED)
    live_fields = (
        select(func.count())
        .select_from(Field)
        .join(Document, Document.id == Field.document_id)
        .where(Field.firm_id == firm_id, live_docs)
    )
    open_flags = (
        (Flag.firm_id == firm_id)
        & (Flag.engagement_id == engagement_id)
        & (Flag.resolved_by.is_(None))
    )
    return EngagementCounts(
        uploads=await _count(
            session,
            select(func.count()).where(
                Upload.firm_id == firm_id, Upload.engagement_id == engagement_id
            ),
        ),
        uploads_needing_attention=await _count(
            session,
            select(func.count()).where(
                Upload.firm_id == firm_id,
                Upload.engagement_id == engagement_id,
                Upload.status.in_([UploadStatus.NEEDS_PASSWORD, UploadStatus.FAILED]),
            ),
        ),
        pages=await _count(
            session,
            select(func.count())
            .select_from(Page)
            .join(Upload, Upload.id == Page.upload_id)
            .where(Page.firm_id == firm_id, Upload.engagement_id == engagement_id),
        ),
        documents=await _count(session, select(func.count()).where(live_docs)),
        documents_verified=await _count(
            session,
            select(func.count()).where(live_docs, Document.status == DocumentStatus.VERIFIED),
        ),
        fields=await _count(session, live_fields),
        fields_verified=await _count(session, live_fields.where(Field.verified_at.is_not(None))),
        open_flags=await _count(session, select(func.count()).where(open_flags)),
        open_error_flags=await count_open_error_flags(session, firm_id, engagement_id),
        expected_missing=await _count(
            session,
            select(func.count()).where(
                ExpectedDocument.firm_id == firm_id,
                ExpectedDocument.engagement_id == engagement_id,
                ExpectedDocument.status == ExpectedDocumentStatus.EXPECTED,
            ),
        ),
    )
