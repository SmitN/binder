"""Export routes: binder PDF and workpaper XLSX, generated in-request."""

import re
from collections.abc import Callable
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.db import get_db
from app.dependencies import CurrentUser, current_user
from app.repos.audit_log import create_audit_log_entry
from app.routers._review import engagement_or_404
from app.services.binder import build_binder
from app.services.export_bundle import ExportBundle, load_export_bundle
from app.services.storage import Storage, get_storage
from app.services.workpaper import build_workpaper

router = APIRouter(tags=["exports"])

PDF = "application/pdf"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def export_filename(bundle: ExportBundle, kind: str, extension: str) -> str:
    """ASCII-only so it's safe in a Content-Disposition header on every browser."""
    name = re.sub(r"[^A-Za-z0-9]+", "_", bundle.client_display_name).strip("_")[:60] or "client"
    return f"{name}_{bundle.tax_year}_{kind}_{bundle.label}.{extension}"


async def _export(
    engagement_id: UUID,
    session: AsyncSession,
    user: CurrentUser,
    *,
    kind: str,
    extension: str,
    media_type: str,
    render: Callable[[ExportBundle], bytes],
) -> Response:
    engagement = await engagement_or_404(session, user.firm_id, engagement_id)
    bundle = await load_export_bundle(session, user.firm_id, engagement)
    # PDF/XLSX rendering is CPU-bound and storage reads are sync: keep the loop free.
    content = await run_in_threadpool(render, bundle)
    await create_audit_log_entry(
        session,
        user.firm_id,
        user_id=user.user_id,
        action="export",
        entity_type="engagement",
        entity_id=engagement.id,
        after={"format": f"{kind}.{extension}", "final": bundle.final},
    )
    await session.commit()
    filename = export_filename(bundle, kind, extension)
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/engagements/{engagement_id}/export/binder.pdf")
async def export_binder(
    engagement_id: UUID,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
    storage: Storage = Depends(get_storage),
) -> Response:
    return await _export(
        engagement_id,
        session,
        user,
        kind="binder",
        extension="pdf",
        media_type=PDF,
        render=lambda bundle: build_binder(bundle, storage),
    )


@router.get("/engagements/{engagement_id}/export/workpaper.xlsx")
async def export_workpaper(
    engagement_id: UUID,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> Response:
    return await _export(
        engagement_id,
        session,
        user,
        kind="workpaper",
        extension="xlsx",
        media_type=XLSX,
        render=build_workpaper,
    )
