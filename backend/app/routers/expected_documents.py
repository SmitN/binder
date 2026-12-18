"""Expected-document checklist: manual entries, waive/unwaive, prior-year copy."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.dependencies import CurrentUser, current_user
from app.models.engagement import Engagement
from app.models.enums import (
    DocType,
    DocumentStatus,
    EngagementStatus,
    ExpectedDocumentSource,
    ExpectedDocumentStatus,
)
from app.models.expected_document import ExpectedDocument
from app.repos.audit_log import create_audit_log_entry
from app.repos.documents import list_documents_by_engagement
from app.repos.engagements import list_engagements_by_client
from app.repos.expected_documents import (
    create_expected_document,
    get_expected_document,
    list_expected_documents_by_engagement,
)
from app.routers._review import engagement_or_404
from app.schemas.expected_documents import (
    ExpectedDocumentCreate,
    ExpectedDocumentOut,
    ExpectedDocumentPatch,
)
from app.services.guards import require_editable_engagement
from app.services.review import revalidate

router = APIRouter(tags=["expected-documents"])

_DOC_TYPE_ORDER = {doc_type: index for index, doc_type in enumerate(DocType)}

# Not recurring year to year, so never carried forward as an expectation.
_NOT_CARRIED_FORWARD = {
    DocType.BLANK,
    DocType.OTHER,
    DocType.PRIOR_YEAR_RETURN,
    DocType.ID_DOCUMENT,
}

ExpectationKey = tuple[DocType, str]


def _key(doc_type: DocType, payer_name: str | None) -> ExpectationKey:
    return (doc_type, (payer_name or "").strip().casefold())


def _sorted(rows: list[ExpectedDocument]) -> list[ExpectedDocument]:
    return sorted(rows, key=lambda r: (_DOC_TYPE_ORDER[r.doc_type], r.payer_name or "", str(r.id)))


def _snapshot(row: ExpectedDocument) -> dict[str, str | None]:
    return {
        "doc_type": row.doc_type.value,
        "payer_name": row.payer_name,
        "source": row.source.value,
        "status": row.status.value,
    }


async def _audit_created(session: AsyncSession, user: CurrentUser, row: ExpectedDocument) -> None:
    await create_audit_log_entry(
        session,
        user.firm_id,
        user_id=user.user_id,
        action="create_expected_document",
        entity_type="expected_document",
        entity_id=row.id,
        after=_snapshot(row),
    )


@router.get(
    "/engagements/{engagement_id}/expected-documents", response_model=list[ExpectedDocumentOut]
)
async def list_expected(
    engagement_id: UUID,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> list[ExpectedDocumentOut]:
    await engagement_or_404(session, user.firm_id, engagement_id)
    rows = list(await list_expected_documents_by_engagement(session, user.firm_id, engagement_id))
    return [ExpectedDocumentOut.model_validate(row) for row in _sorted(rows)]


@router.post(
    "/engagements/{engagement_id}/expected-documents",
    response_model=ExpectedDocumentOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_expected(
    engagement_id: UUID,
    body: ExpectedDocumentCreate,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> ExpectedDocumentOut:
    engagement = await require_editable_engagement(session, user.firm_id, engagement_id)
    existing = await list_expected_documents_by_engagement(session, user.firm_id, engagement_id)
    if _key(body.doc_type, body.payer_name) in {_key(r.doc_type, r.payer_name) for r in existing}:
        raise HTTPException(status.HTTP_409_CONFLICT, "that document is already expected")
    row = await create_expected_document(
        session,
        user.firm_id,
        engagement_id=engagement_id,
        doc_type=body.doc_type,
        payer_name=body.payer_name,
        source=ExpectedDocumentSource.MANUAL,
    )
    await _audit_created(session, user, row)
    await _revalidate_if_reviewing(session, user, engagement)
    await session.commit()
    return ExpectedDocumentOut.model_validate(row)


@router.patch("/expected-documents/{expected_document_id}", response_model=ExpectedDocumentOut)
async def patch_expected(
    expected_document_id: UUID,
    body: ExpectedDocumentPatch,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> ExpectedDocumentOut:
    row = await get_expected_document(session, user.firm_id, expected_document_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "expected document not found")
    engagement = await require_editable_engagement(session, user.firm_id, row.engagement_id)
    if row.status == ExpectedDocumentStatus.RECEIVED:
        # "received" is set by validation when a matching document arrives.
        raise HTTPException(status.HTTP_409_CONFLICT, "document already received")

    before = _snapshot(row)
    row.status = ExpectedDocumentStatus(body.status)
    if _snapshot(row) != before:
        await session.flush()
        await create_audit_log_entry(
            session,
            user.firm_id,
            user_id=user.user_id,
            action="update_expected_document",
            entity_type="expected_document",
            entity_id=row.id,
            before=before,
            after=_snapshot(row),
        )
        # Waiving (or un-waiving) changes whether expected_missing fires.
        await _revalidate_if_reviewing(session, user, engagement)
    await session.commit()
    return ExpectedDocumentOut.model_validate(row)


@router.post(
    "/engagements/{engagement_id}/expected-documents/from-prior-year",
    response_model=list[ExpectedDocumentOut],
    status_code=status.HTTP_201_CREATED,
)
async def copy_from_prior_year(
    engagement_id: UUID,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> list[ExpectedDocumentOut]:
    """Returns only the expectations it created (re-running is a no-op)."""
    engagement = await require_editable_engagement(session, user.firm_id, engagement_id)
    prior = await _prior_engagement(session, user.firm_id, engagement)
    if prior is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no prior-year engagement for this client")

    existing = await list_expected_documents_by_engagement(session, user.firm_id, engagement_id)
    seen = {_key(r.doc_type, r.payer_name) for r in existing}
    created: list[ExpectedDocument] = []
    for document in await list_documents_by_engagement(session, user.firm_id, prior.id):
        key = _key(document.doc_type, document.payer_name)
        if (
            document.status == DocumentStatus.REJECTED
            or document.doc_type in _NOT_CARRIED_FORWARD
            or key in seen
        ):
            continue
        seen.add(key)
        row = await create_expected_document(
            session,
            user.firm_id,
            engagement_id=engagement_id,
            doc_type=document.doc_type,
            payer_name=document.payer_name,
            source=ExpectedDocumentSource.PRIOR_YEAR,
        )
        await _audit_created(session, user, row)
        created.append(row)
    if created:
        await _revalidate_if_reviewing(session, user, engagement)
    await session.commit()
    return [ExpectedDocumentOut.model_validate(row) for row in _sorted(created)]


async def _revalidate_if_reviewing(
    session: AsyncSession, user: CurrentUser, engagement: Engagement
) -> None:
    """Expectation changes decide whether expected_missing fires. Before review the
    pipeline's own validate stage will run anyway, and an engagement still in intake
    shouldn't fill its flag list with documents that simply haven't been uploaded."""
    if engagement.status == EngagementStatus.REVIEW:
        await revalidate(session, user.firm_id, engagement.id)


async def _prior_engagement(
    session: AsyncSession, firm_id: UUID, engagement: Engagement
) -> Engagement | None:
    earlier = [
        e
        for e in await list_engagements_by_client(session, firm_id, engagement.client_id)
        if e.tax_year < engagement.tax_year
    ]
    return max(earlier, key=lambda e: e.tax_year, default=None)
