"""Pages: list, image, manual doc_type / rotation. See docs/ARCHITECTURE.md."""

import asyncio
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.dependencies import CurrentUser, current_user
from app.jobs import pipeline
from app.models.page import Page
from app.repos.audit_log import create_audit_log_entry
from app.repos.engagements import get_engagement
from app.repos.pages import get_page, list_pages_by_engagement
from app.repos.uploads import get_upload
from app.schemas.pages import PageOut, PageUpdate
from app.services import imaging
from app.services.guards import require_editable_engagement
from app.services.storage import ObjectNotFound, Storage, get_storage

router = APIRouter(tags=["pages"])


async def _page_or_404(session: AsyncSession, user: CurrentUser, page_id: UUID) -> Page:
    page = await get_page(session, user.firm_id, page_id)
    if page is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "page not found")
    return page


@router.get("/engagements/{engagement_id}/pages", response_model=list[PageOut])
async def list_pages_route(
    engagement_id: UUID,
    upload_id: Annotated[UUID | None, Query()] = None,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> list[Page]:
    if await get_engagement(session, user.firm_id, engagement_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "engagement not found")
    return list(
        await list_pages_by_engagement(session, user.firm_id, engagement_id, upload_id=upload_id)
    )


@router.get("/pages/{page_id}/image")
async def page_image_route(
    page_id: UUID,
    session: AsyncSession = Depends(get_db),
    storage: Storage = Depends(get_storage),
    user: CurrentUser = Depends(current_user),
) -> Response:
    page = await _page_or_404(session, user, page_id)
    try:
        png = storage.get_bytes(page.s3_image_key)
    except ObjectNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "page image not found") from None
    # Tax documents: never let a shared cache or the disk cache keep a copy.
    return Response(
        content=png, media_type="image/png", headers={"Cache-Control": "private, no-store"}
    )


@router.patch("/pages/{page_id}", response_model=PageOut)
async def update_page_route(
    page_id: UUID,
    body: PageUpdate,
    session: AsyncSession = Depends(get_db),
    storage: Storage = Depends(get_storage),
    user: CurrentUser = Depends(current_user),
) -> Page:
    page = await _page_or_404(session, user, page_id)
    upload = await get_upload(session, user.firm_id, page.upload_id)
    if upload is None:  # pages always have an upload; guards against a dangling row
        raise HTTPException(status.HTTP_404_NOT_FOUND, "page not found")
    await require_editable_engagement(session, user.firm_id, upload.engagement_id)

    reassemble = False
    if body.doc_type is not None and body.doc_type != page.doc_type:
        reassemble = True
        before: dict[str, Any] = {"doc_type": page.doc_type.value if page.doc_type else None}
        page.doc_type = body.doc_type
        # A human said so: as certain as it gets.
        page.classify_confidence = 1.0
        await _audit(
            session, user, page, "page_doc_type_change", before, {"doc_type": body.doc_type.value}
        )

    if body.rotation is not None and body.rotation != page.rotation_applied:
        before = {"rotation": page.rotation_applied}
        original = storage.get_bytes(upload.s3_key)
        kind = imaging.detect_kind(original)
        if kind is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "original file can't be re-rendered")
        rendered = await asyncio.to_thread(
            imaging.render_page, original, kind, page.page_number, body.rotation
        )
        storage.put_bytes(page.s3_image_key, rendered.png, "image/png")
        page.rotation_applied = rendered.rotation_applied
        page.quality_score = rendered.quality_score
        await _audit(session, user, page, "page_rotate", before, {"rotation": body.rotation})

    await session.commit()
    if reassemble:
        # After commit, so the worker sees the new doc_type. Re-assembles the
        # upload; documents a human already worked on are kept.
        pipeline.after_manual_reclassify(user.firm_id, upload.id)
    return page


async def _audit(
    session: AsyncSession,
    user: CurrentUser,
    page: Page,
    action: str,
    before: dict[str, Any],
    after: dict[str, Any],
) -> None:
    await create_audit_log_entry(
        session,
        user.firm_id,
        user_id=user.user_id,
        action=action,
        entity_type="page",
        entity_id=page.id,
        before=before,
        after=after,
    )
