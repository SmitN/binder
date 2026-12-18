"""Field verification routes: verify / correct / unverify one field."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.dependencies import CurrentUser, current_user
from app.models.enums import DocumentStatus
from app.models.field import Field
from app.repos.audit_log import create_audit_log_entry
from app.repos.fields import list_fields_by_document
from app.routers._review import document_or_404, field_or_404
from app.schemas.fields import FieldOut, FieldPatch
from app.services.guards import require_editable_engagement
from app.services.review import (
    field_snapshot,
    is_unreadable,
    mark_unverified,
    mark_verified,
    revalidate,
    rollup_document_status,
    spec_map,
)

router = APIRouter(tags=["fields"])

_ACTIONS = {"verify": "verify_field", "correct": "correct_field", "unverify": "unverify_field"}


@router.patch("/fields/{field_id}", response_model=FieldOut)
async def patch_field(
    field_id: UUID,
    body: FieldPatch,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> FieldOut:
    field = await field_or_404(session, user.firm_id, field_id)
    document = await document_or_404(session, user.firm_id, field.document_id)
    await require_editable_engagement(session, user.firm_id, document.engagement_id)
    if document.status not in (DocumentStatus.EXTRACTED, DocumentStatus.VERIFIED):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"fields of a {document.status.value} document can't be reviewed",
        )

    before = field_snapshot(field)
    _apply(field, body, user)
    fields = await list_fields_by_document(session, user.firm_id, document.id)
    rollup_document_status(document, fields)
    await session.flush()
    await revalidate(session, user.firm_id, document.engagement_id)
    await create_audit_log_entry(
        session,
        user.firm_id,
        user_id=user.user_id,
        action=_ACTIONS[body.action],
        entity_type="field",
        entity_id=field.id,
        before=before,
        after=field_snapshot(field),
    )
    await session.commit()
    await session.refresh(field)
    return FieldOut.from_row(field, spec_map(document.doc_type).get(field.field_key))


def _apply(field: Field, body: FieldPatch, user: CurrentUser) -> None:
    if body.action == "verify":
        if is_unreadable(field):
            raise HTTPException(
                status.HTTP_409_CONFLICT, "an unreadable field must be corrected, not verified"
            )
        mark_verified(field, user.user_id)
    elif body.action == "correct":
        field.corrected_value = body.corrected_value
        mark_verified(field, user.user_id)
    else:
        mark_unverified(field)
