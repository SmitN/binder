"""DB + storage builders for the review/export tests (kept out of conftest.py)."""

import io
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.models.client import Client
from app.models.document import Document
from app.models.engagement import Engagement
from app.models.enums import DocType, DocumentStatus, EngagementStatus, FlagSeverity, UploadedBy
from app.models.field import Field
from app.models.flag import Flag
from app.models.page import Page
from app.models.upload import Upload
from app.services.storage import InMemoryStorage, object_key
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession


def png_bytes(color: str = "white", size: tuple[int, int] = (170, 220)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


@dataclass
class Engagement_:
    firm_id: uuid.UUID
    client: Client
    engagement: Engagement
    upload: Upload
    pages: list[Page] = field(default_factory=list)


async def make_engagement(
    session: AsyncSession,
    firm_id: uuid.UUID,
    *,
    display_name: str = "Jane Q. Client",
    tax_year: int = 2025,
    status: EngagementStatus = EngagementStatus.REVIEW,
    client: Client | None = None,
) -> Engagement_:
    if client is None:
        client = Client(firm_id=firm_id, display_name=display_name)
        session.add(client)
        await session.flush()
    engagement = Engagement(firm_id=firm_id, client_id=client.id, tax_year=tax_year, status=status)
    session.add(engagement)
    await session.flush()
    upload = Upload(
        firm_id=firm_id,
        engagement_id=engagement.id,
        uploaded_by=UploadedBy.USER,
        original_filename="shoebox.pdf",
        s3_key=object_key(firm_id, engagement.id, "uploads", f"{uuid.uuid4()}.pdf"),
        mime="application/pdf",
    )
    session.add(upload)
    await session.flush()
    return Engagement_(firm_id, client, engagement, upload)


async def add_page(
    session: AsyncSession, storage: InMemoryStorage | None, eng: Engagement_
) -> Page:
    page_id = uuid.uuid4()
    key = object_key(eng.firm_id, eng.engagement.id, "pages", f"{page_id}.png")
    page = Page(
        id=page_id,
        firm_id=eng.firm_id,
        upload_id=eng.upload.id,
        page_number=len(eng.pages) + 1,
        s3_image_key=key,
        status="classified",
    )
    session.add(page)
    await session.flush()
    if storage is not None:
        storage.put_bytes(key, png_bytes(), "image/png")
    eng.pages.append(page)
    return page


async def add_document(
    session: AsyncSession,
    storage: InMemoryStorage | None,
    eng: Engagement_,
    *,
    doc_type: DocType = DocType.W2,
    payer_name: str | None = "Acme Corp",
    pages: int = 1,
    status: DocumentStatus = DocumentStatus.EXTRACTED,
    fields: dict[str, tuple[str, float]] | None = None,
) -> tuple[Document, list[Field]]:
    page_rows = [await add_page(session, storage, eng) for _ in range(pages)]
    document = Document(
        firm_id=eng.firm_id,
        engagement_id=eng.engagement.id,
        doc_type=doc_type,
        payer_name=payer_name,
        tax_year_detected=eng.engagement.tax_year,
        page_ids=[str(p.id) for p in page_rows],
        status=status,
        confidence=0.9,
    )
    session.add(document)
    await session.flush()
    rows: list[Field] = []
    for key, (value, confidence) in (fields or {}).items():
        row = Field(
            firm_id=eng.firm_id,
            document_id=document.id,
            field_key=key,
            value_raw=value,
            value_normalized=value or None,
            confidence=confidence,
            source_page_id=page_rows[0].id,
        )
        session.add(row)
        rows.append(row)
    await session.flush()
    return document, rows


async def add_flag(
    session: AsyncSession,
    eng: Engagement_,
    *,
    severity: FlagSeverity = FlagSeverity.ERROR,
    rule_key: str = "w2.ss_tax_rate",
    related: list[Field] | None = None,
    resolved_by: uuid.UUID | None = None,
) -> Flag:
    flag = Flag(
        firm_id=eng.firm_id,
        engagement_id=eng.engagement.id,
        rule_key=rule_key,
        severity=severity,
        message="Box 4 is not 6.2% of Box 3",
        related_field_ids=[str(f.id) for f in related or []],
        resolved_by=resolved_by,
        resolution_note="checked" if resolved_by else None,
    )
    session.add(flag)
    await session.flush()
    return flag


async def verify_all_fields(session: AsyncSession, rows: list[Field], user_id: uuid.UUID) -> None:
    for row in rows:
        row.verified_by = user_id
        row.verified_at = datetime.now(UTC)
    await session.flush()


W2_FIELDS: dict[str, tuple[str, float]] = {
    "recipient_tin": ("123-45-6789", 0.98),
    "payer_tin": ("12-3456789", 0.97),
    "wages": ("50000.00", 0.95),
    "federal_withholding": ("6000.00", 0.93),
    "ss_wages": ("50000.00", 0.95),
    "ss_tax": ("3100.00", 0.95),
}
