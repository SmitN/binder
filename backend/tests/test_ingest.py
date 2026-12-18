import logging
import uuid

import pytest
from app.jobs import ingest, pipeline
from app.jobs.ingest import page_image_key, page_text_key, run_ingest
from app.models.document import Document
from app.models.enums import DocType, FlagSeverity, UploadStatus
from app.models.field import Field
from app.models.flag import Flag
from app.repos.pages import list_pages_by_upload
from app.repos.uploads import get_upload
from app.services.storage import InMemoryStorage
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import AuthedUser
from tests.intake_helpers import (
    PASSWORD,
    create_engagement,
    encrypt_pdf,
    make_jpeg,
    make_pdf,
    make_png,
    upload_files,
)


@pytest.fixture
def after_ingest_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[uuid.UUID, uuid.UUID]]:
    calls: list[tuple[uuid.UUID, uuid.UUID]] = []
    monkeypatch.setattr(pipeline, "after_ingest", lambda f, u: calls.append((f, u)))
    return calls


async def _upload(
    client: AsyncClient, admin: AuthedUser, name: str, data: bytes
) -> tuple[str, uuid.UUID]:
    engagement_id = await create_engagement(client, admin)
    [upload] = await upload_files(client, admin, engagement_id, [(name, data)])
    return engagement_id, uuid.UUID(upload["id"])


async def test_ingest_multi_page_pdf(
    client: AsyncClient,
    db_session: AsyncSession,
    storage: InMemoryStorage,
    admin: AuthedUser,
    after_ingest_calls: list[tuple[uuid.UUID, uuid.UUID]],
) -> None:
    engagement_id, upload_id = await _upload(client, admin, "w2s.pdf", make_pdf(3))

    status = await run_ingest(db_session, admin.firm_id, upload_id, storage)

    assert status is UploadStatus.PROCESSED
    upload = await get_upload(db_session, admin.firm_id, upload_id)
    assert upload is not None and upload.status is UploadStatus.PROCESSED
    pages = await list_pages_by_upload(db_session, admin.firm_id, upload_id)
    assert [p.page_number for p in pages] == [1, 2, 3]
    eng = uuid.UUID(engagement_id)
    for page in pages:
        assert page.status == "ready"
        assert page.s3_image_key == page_image_key(admin.firm_id, eng, page.id)
        assert storage.objects[page.s3_image_key][1] == "image/png"
        assert page.quality_score is not None and 0 <= page.quality_score <= 1
        text = storage.get_bytes(page_text_key(admin.firm_id, eng, page.id)).decode()
        assert f"page {page.page_number}" in text
    assert after_ingest_calls == [(admin.firm_id, upload_id)]


@pytest.mark.parametrize(("name", "builder"), [("scan.png", make_png), ("photo.jpg", make_jpeg)])
async def test_ingest_images(
    client: AsyncClient,
    db_session: AsyncSession,
    storage: InMemoryStorage,
    admin: AuthedUser,
    after_ingest_calls: list[tuple[uuid.UUID, uuid.UUID]],
    name: str,
    builder,
) -> None:
    engagement_id, upload_id = await _upload(client, admin, name, builder())

    assert await run_ingest(db_session, admin.firm_id, upload_id, storage) is UploadStatus.PROCESSED

    [page] = await list_pages_by_upload(db_session, admin.firm_id, upload_id)
    text_key = page_text_key(admin.firm_id, uuid.UUID(engagement_id), page.id)
    assert storage.get_bytes(text_key) == b""
    assert storage.get_bytes(page.s3_image_key).startswith(b"\x89PNG")
    assert len(after_ingest_calls) == 1


async def test_reingest_replaces_pages_and_derived_rows(
    client: AsyncClient,
    db_session: AsyncSession,
    storage: InMemoryStorage,
    admin: AuthedUser,
    after_ingest_calls: list[tuple[uuid.UUID, uuid.UUID]],
) -> None:
    engagement_id, upload_id = await _upload(client, admin, "w2s.pdf", make_pdf(2))
    await run_ingest(db_session, admin.firm_id, upload_id, storage)
    first = list(await list_pages_by_upload(db_session, admin.firm_id, upload_id))
    old_keys = [p.s3_image_key for p in first]

    # Simulate downstream stages having run on these pages.
    doc = Document(
        firm_id=admin.firm_id,
        engagement_id=uuid.UUID(engagement_id),
        doc_type=DocType.W2,
        page_ids=[str(first[0].id)],
    )
    db_session.add(doc)
    await db_session.flush()
    field = Field(
        firm_id=admin.firm_id,
        document_id=doc.id,
        field_key="wages",
        value_raw="1.00",
        confidence=0.9,
        source_page_id=first[0].id,
    )
    db_session.add(field)
    await db_session.flush()
    flag = Flag(
        firm_id=admin.firm_id,
        engagement_id=uuid.UUID(engagement_id),
        rule_key="w2.ss_rate",
        severity=FlagSeverity.WARN,
        message="Box 4 is not 6.2% of Box 3",
        related_field_ids=[str(field.id)],
    )
    db_session.add(flag)
    await db_session.flush()
    doc_id, field_id, flag_id = doc.id, field.id, flag.id

    assert await run_ingest(db_session, admin.firm_id, upload_id, storage) is UploadStatus.PROCESSED

    second = await list_pages_by_upload(db_session, admin.firm_id, upload_id)
    assert [p.page_number for p in second] == [1, 2]
    assert not {p.id for p in first} & {p.id for p in second}
    for key in old_keys:
        assert not storage.exists(key)
    for page in second:
        assert storage.exists(page.s3_image_key)
    assert await db_session.get(Document, doc_id) is None
    assert await db_session.get(Field, field_id) is None
    assert await db_session.get(Flag, flag_id) is None
    assert len(after_ingest_calls) == 2


async def test_encrypted_pdf_needs_password(
    client: AsyncClient,
    db_session: AsyncSession,
    storage: InMemoryStorage,
    admin: AuthedUser,
    after_ingest_calls: list[tuple[uuid.UUID, uuid.UUID]],
) -> None:
    data = encrypt_pdf(make_pdf(1), user_password=PASSWORD)
    _, upload_id = await _upload(client, admin, "locked.pdf", data)

    assert (
        await run_ingest(db_session, admin.firm_id, upload_id, storage)
        is UploadStatus.NEEDS_PASSWORD
    )

    assert await list_pages_by_upload(db_session, admin.firm_id, upload_id) == []
    assert after_ingest_calls == []


async def test_corrupt_file_fails_without_leaking_details(
    client: AsyncClient,
    db_session: AsyncSession,
    storage: InMemoryStorage,
    admin: AuthedUser,
    after_ingest_calls: list[tuple[uuid.UUID, uuid.UUID]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    _, upload_id = await _upload(client, admin, "secret-name-123.pdf", b"%PDF-1.7 broken")
    objects_before = set(storage.objects)

    with caplog.at_level(logging.DEBUG, logger=ingest.__name__):
        status = await run_ingest(db_session, admin.firm_id, upload_id, storage)

    assert status is UploadStatus.FAILED
    assert set(storage.objects) == objects_before  # nothing half-written left behind
    assert after_ingest_calls == []
    assert str(upload_id) in caplog.text
    assert "secret-name-123" not in caplog.text


async def test_failure_midway_keeps_previous_pages(
    client: AsyncClient,
    db_session: AsyncSession,
    storage: InMemoryStorage,
    admin: AuthedUser,
    after_ingest_calls: list[tuple[uuid.UUID, uuid.UUID]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engagement_id, upload_id = await _upload(client, admin, "w2s.pdf", make_pdf(2))
    await run_ingest(db_session, admin.firm_id, upload_id, storage)
    before = [p.id for p in await list_pages_by_upload(db_session, admin.firm_id, upload_id)]

    real_put = storage.put_bytes
    calls = {"n": 0}

    def flaky_put(key: str, data: bytes, content_type: str) -> None:
        calls["n"] += 1
        if calls["n"] == 3:
            raise RuntimeError("storage down")
        real_put(key, data, content_type)

    monkeypatch.setattr(storage, "put_bytes", flaky_put)

    assert await run_ingest(db_session, admin.firm_id, upload_id, storage) is UploadStatus.FAILED

    after = [p.id for p in await list_pages_by_upload(db_session, admin.firm_id, upload_id)]
    assert after == before
    for page_id in before:
        assert storage.exists(page_image_key(admin.firm_id, uuid.UUID(engagement_id), page_id))


async def test_missing_or_cross_firm_upload_is_a_noop(
    client: AsyncClient,
    db_session: AsyncSession,
    storage: InMemoryStorage,
    admin: AuthedUser,
    other_firm_admin: AuthedUser,
    after_ingest_calls: list[tuple[uuid.UUID, uuid.UUID]],
) -> None:
    _, upload_id = await _upload(client, admin, "w2s.pdf", make_pdf(1))
    assert await run_ingest(db_session, admin.firm_id, uuid.uuid4(), storage) is None
    assert await run_ingest(db_session, other_firm_admin.firm_id, upload_id, storage) is None
    upload = await get_upload(db_session, admin.firm_id, upload_id)
    assert upload is not None and upload.status is UploadStatus.RECEIVED
    assert after_ingest_calls == []
