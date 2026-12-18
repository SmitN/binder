"""Document review routes (docs/ARCHITECTURE.md → Documents, fields, flags)."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app import queue
from app.db import get_db
from app.dependencies import CurrentUser, current_user
from app.models.document import Document
from app.models.enums import DocType, DocumentStatus
from app.repos.audit_log import create_audit_log_entry
from app.repos.documents import list_documents_by_engagement
from app.repos.fields import (
    delete_fields_for_document,
    list_fields_by_document,
    list_fields_for_documents,
)
from app.repos.flags import delete_flags_referencing_fields, list_flags_by_engagement
from app.repos.pages import list_pages_by_engagement
from app.routers._review import document_or_404, engagement_or_404
from app.schemas.documents import (
    DocumentDetail,
    DocumentOut,
    DocumentPatch,
    document_detail,
    document_out,
)
from app.services.guards import require_editable_engagement
from app.services.review import (
    document_snapshot,
    field_snapshot,
    is_unreadable,
    is_verified,
    mark_verified,
    needs_individual_review,
    revalidate,
)

router = APIRouter(tags=["documents"])

_DOC_TYPE_ORDER = {doc_type: index for index, doc_type in enumerate(DocType)}


def _sort_key(document: Document) -> tuple[int, str, str]:
    return (_DOC_TYPE_ORDER[document.doc_type], document.payer_name or "", str(document.id))


@router.get("/engagements/{engagement_id}/documents", response_model=list[DocumentOut])
async def list_documents(
    engagement_id: UUID,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> list[DocumentOut]:
    await engagement_or_404(session, user.firm_id, engagement_id)
    documents = sorted(
        await list_documents_by_engagement(session, user.firm_id, engagement_id), key=_sort_key
    )
    fields = await list_fields_for_documents(session, user.firm_id, [d.id for d in documents])
    return [document_out(d, [f for f in fields if f.document_id == d.id]) for d in documents]


@router.get("/documents/{document_id}", response_model=DocumentDetail)
async def get_document_detail(
    document_id: UUID,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> DocumentDetail:
    document = await document_or_404(session, user.firm_id, document_id)
    fields = await list_fields_by_document(session, user.firm_id, document.id)
    return document_detail(document, fields)


@router.patch("/documents/{document_id}", response_model=DocumentDetail)
async def patch_document(
    document_id: UUID,
    body: DocumentPatch,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> DocumentDetail:
    document = await document_or_404(session, user.firm_id, document_id)
    await require_editable_engagement(session, user.firm_id, document.engagement_id)
    before = document_snapshot(document)
    reextract = False

    if body.status is not None:
        action = "reject_document"
        document.status = DocumentStatus.REJECTED
    elif body.doc_type is not None and body.doc_type != document.doc_type:
        action = "change_doc_type"
        await _change_doc_type(session, user, document, body.doc_type)
        reextract = True
    else:
        action = "update_document"
    if "payer_name" in body.model_fields_set:
        document.payer_name = body.payer_name

    after = document_snapshot(document)
    if after != before:
        await session.flush()
        # Rejection, a new type and a payer rename all change rule inputs
        # (duplicates, expected-document matching, the dropped fields' flags).
        await revalidate(session, user.firm_id, document.engagement_id)
        await create_audit_log_entry(
            session,
            user.firm_id,
            user_id=user.user_id,
            action=action,
            entity_type="document",
            entity_id=document.id,
            before=before,
            after=after,
        )
    await session.commit()
    if reextract:
        # Only after commit, so the worker sees the document back in `classified`.
        _enqueue_extract(user, document)
    fields = await list_fields_by_document(session, user.firm_id, document.id)
    return document_detail(document, fields)


def _enqueue_extract(user: CurrentUser, document: Document) -> None:
    # Imported lazily: the extract job pulls in the LLM client, which the API
    # process otherwise never needs at import time.
    from app.jobs.extract import extract_document_job

    queue.enqueue(extract_document_job, str(user.firm_id), str(document.id))


async def _change_doc_type(
    session: AsyncSession, user: CurrentUser, document: Document, doc_type: DocType
) -> None:
    # The old fields belong to the old schema; re-extraction rebuilds them as drafts.
    dropped = await delete_fields_for_document(session, user.firm_id, document.id)
    await delete_flags_referencing_fields(session, user.firm_id, document.engagement_id, dropped)
    document.doc_type = doc_type
    document.status = DocumentStatus.CLASSIFIED
    # Pin the pages too, so a later re-assembly of the upload agrees with the human.
    page_ids = {str(pid) for pid in (document.page_ids or [])}
    pages = await list_pages_by_engagement(session, user.firm_id, document.engagement_id)
    for page in pages:
        if str(page.id) in page_ids:
            page.doc_type = doc_type
            page.classify_confidence = 1.0


@router.post("/documents/{document_id}/verify", response_model=DocumentDetail)
async def verify_document(
    document_id: UUID,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> DocumentDetail:
    document = await document_or_404(session, user.firm_id, document_id)
    await require_editable_engagement(session, user.firm_id, document.engagement_id)
    if document.status not in (DocumentStatus.EXTRACTED, DocumentStatus.VERIFIED):
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"a {document.status.value} document can't be verified"
        )
    fields = await list_fields_by_document(session, user.firm_id, document.id)
    flags = await list_flags_by_engagement(session, user.firm_id, document.engagement_id)
    pending = needs_individual_review(fields, flags) + [
        f for f in fields if not is_verified(f) and is_unreadable(f)
    ]
    pending_ids = sorted({str(field.id) for field in pending})
    if pending_ids:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "message": (
                    f"{len(pending_ids)} field(s) still need individual review "
                    "(low confidence, unreadable or flagged) before verifying the document"
                ),
                "field_ids": pending_ids,
            },
        )

    before = document_snapshot(document)
    now = datetime.now(UTC)
    for field in fields:
        if is_verified(field):
            continue
        field_before = field_snapshot(field)
        mark_verified(field, user.user_id, now)
        await create_audit_log_entry(
            session,
            user.firm_id,
            user_id=user.user_id,
            action="verify_field",
            entity_type="field",
            entity_id=field.id,
            before=field_before,
            after=field_snapshot(field),
        )
    document.status = DocumentStatus.VERIFIED
    await session.flush()
    await create_audit_log_entry(
        session,
        user.firm_id,
        user_id=user.user_id,
        action="verify_document",
        entity_type="document",
        entity_id=document.id,
        before=before,
        after=document_snapshot(document),
    )
    await session.commit()
    return document_detail(document, fields)
