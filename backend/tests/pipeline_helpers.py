"""Helpers shared by the pipeline test modules (not a conftest: that file is the
lead's)."""

import io
import uuid
from dataclasses import dataclass

from app.devtools.synthetic_docs import extract_page_texts
from app.jobs._pages import text_layer_key
from app.models.client import Client
from app.models.engagement import Engagement
from app.models.enums import EngagementStatus, PageStatus, UploadedBy, UploadStatus
from app.models.firm import Firm
from app.models.page import Page
from app.models.upload import Upload
from app.services.storage import InMemoryStorage, object_key
from PIL import Image, ImageDraw
from sqlalchemy.ext.asyncio import AsyncSession


def png(*, content: bool) -> bytes:
    img = Image.new("RGB", (200, 260), "white")
    if content:
        ImageDraw.Draw(img).rectangle((20, 20, 180, 120), fill="black")
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


WHITE_PNG = png(content=False)
CONTENT_PNG = png(content=True)


@dataclass
class EngagementFixture:
    firm_id: uuid.UUID
    engagement: Engagement


async def make_engagement(session: AsyncSession, *, tax_year: int = 2025) -> EngagementFixture:
    firm = Firm(name="Pipeline Test Firm")
    session.add(firm)
    await session.flush()
    client = Client(firm_id=firm.id, display_name="Sample Client")
    session.add(client)
    await session.flush()
    engagement = Engagement(firm_id=firm.id, client_id=client.id, tax_year=tax_year,
                            status=EngagementStatus.PROCESSING)
    session.add(engagement)
    await session.flush()
    return EngagementFixture(firm.id, engagement)


async def add_upload(
    session: AsyncSession, storage: InMemoryStorage, fx: EngagementFixture, pdf: bytes,
    *, quality: float = 0.9,
) -> tuple[Upload, list[Page]]:
    """An ingested upload: pages rows + PNG + text layer in storage, as ingest leaves
    them (status processed, pages ready)."""
    upload = Upload(
        firm_id=fx.firm_id, engagement_id=fx.engagement.id, uploaded_by=UploadedBy.USER,
        original_filename="sample.pdf", s3_key=f"{fx.firm_id}/{fx.engagement.id}/u.pdf",
        mime="application/pdf", status=UploadStatus.PROCESSED,
    )
    session.add(upload)
    await session.flush()
    pages = []
    for number, text in enumerate(extract_page_texts(pdf), start=1):
        page_id = uuid.uuid4()
        image_key = object_key(fx.firm_id, fx.engagement.id, "pages", f"{page_id}.png")
        storage.put_bytes(image_key, CONTENT_PNG if text.strip() else WHITE_PNG, "image/png")
        storage.put_bytes(text_layer_key(fx.firm_id, fx.engagement.id, page_id),
                          text.encode(), "text/plain")
        page = Page(id=page_id, firm_id=fx.firm_id, upload_id=upload.id, page_number=number,
                    s3_image_key=image_key, status=PageStatus.READY, quality_score=quality)
        session.add(page)
        pages.append(page)
    await session.flush()
    return upload, pages
