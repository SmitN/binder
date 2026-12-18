import io
import logging
import uuid

import pytest
from app.config import get_settings
from app.jobs.ingest import ingest_job, page_text_key, run_ingest
from app.models.document import Document
from app.models.enums import DocType, EngagementStatus, FlagSeverity, UploadStatus
from app.models.field import Field
from app.models.flag import Flag
from app.models.page import Page
from app.models.upload import Upload
from app.repos.audit_log import list_audit_log
from app.repos.engagements import get_engagement, set_engagement_status
from app.repos.pages import list_pages_by_upload
from app.repos.uploads import get_upload, set_upload_status
from app.services import imaging
from app.services.storage import InMemoryStorage
from httpx import AsyncClient
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import AuthedUser, EnqueuedJob
from tests.intake_helpers import (
    PASSWORD,
    create_engagement,
    encrypt_pdf,
    make_heic,
    make_jpeg,
    make_pdf,
    make_png,
    make_preparer,
    make_tiff,
    upload_files,
)


async def _ingested(
    client: AsyncClient,
    db_session: AsyncSession,
    storage: InMemoryStorage,
    user: AuthedUser,
    data: bytes,
    name: str = "w2.pdf",
) -> tuple[str, str]:
    engagement_id = await create_engagement(client, user)
    [upload] = await upload_files(client, user, engagement_id, [(name, data)])
    await run_ingest(db_session, user.firm_id, uuid.UUID(upload["id"]), storage)
    return engagement_id, str(upload["id"])


# --- upload --------------------------------------------------------------------


async def test_upload_stores_files_and_enqueues_ingest(
    client: AsyncClient,
    db_session: AsyncSession,
    storage: InMemoryStorage,
    admin: AuthedUser,
    enqueued: list[EnqueuedJob],
) -> None:
    engagement_id = await create_engagement(client, admin)
    files = [
        ("C:\\Users\\pat\\w2.pdf", make_pdf(1)),
        ("scan.png", make_png()),
        ("photo.jpg", make_jpeg()),
        ("phone.heic", make_heic()),
        ("fax.tif", make_tiff()),
    ]

    body = await upload_files(client, admin, engagement_id, files)

    assert [u["original_filename"] for u in body] == [
        "w2.pdf",
        "scan.png",
        "photo.jpg",
        "phone.heic",
        "fax.tif",
    ]
    assert [u["mime"] for u in body] == [
        "application/pdf",
        "image/png",
        "image/jpeg",
        "image/heic",
        "image/tiff",
    ]
    assert {u["status"] for u in body} == {"received"}
    assert {u["page_count"] for u in body} == {0}
    assert [(job.func, job.args) for job in enqueued] == [
        (ingest_job, (str(admin.firm_id), u["id"])) for u in body
    ]
    for u, (_, data) in zip(body, files, strict=True):
        upload = await get_upload(db_session, admin.firm_id, uuid.UUID(u["id"]))
        assert upload is not None
        assert upload.s3_key.startswith(f"{admin.firm_id}/{engagement_id}/uploads/{u['id']}")
        assert storage.get_bytes(upload.s3_key) == data
    engagement = await get_engagement(db_session, admin.firm_id, uuid.UUID(engagement_id))
    assert engagement is not None and engagement.status is EngagementStatus.PROCESSING


async def test_upload_ignores_client_extension_and_mime(
    client: AsyncClient, admin: AuthedUser, storage: InMemoryStorage
) -> None:
    engagement_id = await create_engagement(client, admin)
    resp = await client.post(
        f"/api/engagements/{engagement_id}/uploads",
        files=[("files", ("doc.pdf", make_png(), "application/pdf"))],
        headers=admin.headers,
    )
    assert resp.status_code == 201
    assert resp.json()[0]["mime"] == "image/png"


async def test_upload_unsupported_type_is_415_and_stores_nothing(
    client: AsyncClient, admin: AuthedUser, storage: InMemoryStorage, enqueued: list[EnqueuedJob]
) -> None:
    engagement_id = await create_engagement(client, admin)
    resp = await client.post(
        f"/api/engagements/{engagement_id}/uploads",
        files=[
            ("files", ("ok.pdf", make_pdf(1), "application/pdf")),
            ("files", ("evil.pdf", b"MZ\x90\x00 not a pdf", "application/pdf")),
        ],
        headers=admin.headers,
    )
    assert resp.status_code == 415
    assert storage.objects == {}
    assert enqueued == []
    resp = await client.get(f"/api/engagements/{engagement_id}/uploads", headers=admin.headers)
    assert resp.json() == []


async def test_upload_too_large_is_413(
    client: AsyncClient,
    admin: AuthedUser,
    storage: InMemoryStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    engagement_id = await create_engagement(client, admin)
    big = b"%PDF-1.7\n" + b"0" * (1024 * 1024)
    resp = await client.post(
        f"/api/engagements/{engagement_id}/uploads",
        files=[("files", ("big.pdf", big, "application/pdf"))],
        headers=admin.headers,
    )
    assert resp.status_code == 413
    assert storage.objects == {}


async def test_upload_batch_limits_are_413(
    client: AsyncClient,
    admin: AuthedUser,
    storage: InMemoryStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers import uploads as uploads_router

    engagement_id = await create_engagement(client, admin)
    url = f"/api/engagements/{engagement_id}/uploads"
    monkeypatch.setattr(uploads_router, "MAX_FILES_PER_REQUEST", 2)
    files = [("files", (f"{i}.pdf", make_pdf(1), "application/pdf")) for i in range(3)]
    resp = await client.post(url, files=files, headers=admin.headers)
    assert resp.status_code == 413
    monkeypatch.setattr(uploads_router, "MAX_FILES_PER_REQUEST", 25)
    monkeypatch.setattr(uploads_router, "MAX_REQUEST_MB", 1)
    big = b"%PDF-1.7\n" + b"0" * (600 * 1024)
    files = [("files", (f"{i}.pdf", big, "application/pdf")) for i in range(2)]
    resp = await client.post(url, files=files, headers=admin.headers)
    assert resp.status_code == 413
    assert storage.objects == {}


async def test_upload_requires_files(client: AsyncClient, admin: AuthedUser) -> None:
    engagement_id = await create_engagement(client, admin)
    resp = await client.post(f"/api/engagements/{engagement_id}/uploads", headers=admin.headers)
    assert resp.status_code == 422


async def test_upload_to_complete_engagement_is_409(
    client: AsyncClient, admin: AuthedUser, db_session: AsyncSession
) -> None:
    engagement_id = await create_engagement(client, admin)
    await set_engagement_status(
        db_session, admin.firm_id, uuid.UUID(engagement_id), EngagementStatus.COMPLETE
    )
    resp = await client.post(
        f"/api/engagements/{engagement_id}/uploads",
        files=[("files", ("a.png", make_png(), "image/png"))],
        headers=admin.headers,
    )
    assert resp.status_code == 409


async def test_upload_reopens_review_to_processing(
    client: AsyncClient, admin: AuthedUser, db_session: AsyncSession
) -> None:
    engagement_id = await create_engagement(client, admin)
    eng = uuid.UUID(engagement_id)
    await set_engagement_status(db_session, admin.firm_id, eng, EngagementStatus.REVIEW)
    await upload_files(client, admin, engagement_id, [("a.png", make_png())])
    engagement = await get_engagement(db_session, admin.firm_id, eng)
    assert engagement is not None and engagement.status is EngagementStatus.PROCESSING


async def test_list_uploads_with_page_counts(
    client: AsyncClient, db_session: AsyncSession, storage: InMemoryStorage, admin: AuthedUser
) -> None:
    engagement_id, upload_id = await _ingested(client, db_session, storage, admin, make_pdf(2))
    resp = await client.get(f"/api/engagements/{engagement_id}/uploads", headers=admin.headers)
    assert resp.status_code == 200
    [upload] = resp.json()
    assert upload["id"] == upload_id
    assert upload["status"] == "processed"
    assert upload["page_count"] == 2


# --- unlock / retry ------------------------------------------------------------


async def test_unlock_flow_never_persists_password(
    client: AsyncClient,
    db_session: AsyncSession,
    storage: InMemoryStorage,
    admin: AuthedUser,
    enqueued: list[EnqueuedJob],
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "s3cret-Unlock-Phrase"  # noqa: S105
    data = encrypt_pdf(make_pdf(2), user_password=secret)
    engagement_id, upload_id = await _ingested(client, db_session, storage, admin, data)
    upload = await get_upload(db_session, admin.firm_id, uuid.UUID(upload_id))
    assert upload is not None and upload.status is UploadStatus.NEEDS_PASSWORD
    enqueued.clear()
    url = f"/api/uploads/{upload_id}/unlock"

    with caplog.at_level(logging.DEBUG):
        wrong = await client.post(url, json={"password": "wrong-guess"}, headers=admin.headers)
        assert wrong.status_code == 400
        assert "wrong-guess" not in wrong.text
        assert enqueued == []

        resp = await client.post(url, json={"password": secret}, headers=admin.headers)

    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "received"
    assert [(job.func, job.args) for job in enqueued] == [
        (ingest_job, (str(admin.firm_id), upload_id))
    ]
    assert secret not in caplog.text
    assert not imaging.is_encrypted_pdf(storage.get_bytes(upload.s3_key))
    for stored, _ in storage.objects.values():
        assert secret.encode() not in stored
    for entry in await list_audit_log(db_session, admin.firm_id):
        assert secret not in repr(entry.before) + repr(entry.after)

    assert (
        await run_ingest(db_session, admin.firm_id, uuid.UUID(upload_id), storage)
        is UploadStatus.PROCESSED
    )
    assert len(await list_pages_by_upload(db_session, admin.firm_id, uuid.UUID(upload_id))) == 2


async def test_unlock_validation_and_state(
    client: AsyncClient, db_session: AsyncSession, storage: InMemoryStorage, admin: AuthedUser
) -> None:
    _, upload_id = await _ingested(client, db_session, storage, admin, make_pdf(1))
    url = f"/api/uploads/{upload_id}/unlock"
    resp = await client.post(url, json={"password": "x"}, headers=admin.headers)
    assert resp.status_code == 409  # processed, not waiting for a password
    resp = await client.post(url, json={"password": "", "extra": 1}, headers=admin.headers)
    assert resp.status_code == 422
    long_password = "p" * 5000
    resp = await client.post(url, json={"password": long_password}, headers=admin.headers)
    assert resp.status_code == 422
    assert long_password not in resp.text


async def test_retry_only_failed_uploads(
    client: AsyncClient,
    db_session: AsyncSession,
    storage: InMemoryStorage,
    admin: AuthedUser,
    enqueued: list[EnqueuedJob],
) -> None:
    _, upload_id = await _ingested(client, db_session, storage, admin, b"%PDF-1.7 broken")
    upload = await get_upload(db_session, admin.firm_id, uuid.UUID(upload_id))
    assert upload is not None and upload.status is UploadStatus.FAILED
    enqueued.clear()

    resp = await client.post(f"/api/uploads/{upload_id}/retry", headers=admin.headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "received"
    assert [(job.func, job.args) for job in enqueued] == [
        (ingest_job, (str(admin.firm_id), upload_id))
    ]

    resp = await client.post(f"/api/uploads/{upload_id}/retry", headers=admin.headers)
    assert resp.status_code == 409


async def test_unlock_and_retry_blocked_on_complete_engagement(
    client: AsyncClient, db_session: AsyncSession, storage: InMemoryStorage, admin: AuthedUser
) -> None:
    engagement_id, upload_id = await _ingested(
        client, db_session, storage, admin, b"%PDF-1.7 broken"
    )
    await set_engagement_status(
        db_session, admin.firm_id, uuid.UUID(engagement_id), EngagementStatus.COMPLETE
    )
    assert (
        await client.post(f"/api/uploads/{upload_id}/retry", headers=admin.headers)
    ).status_code == 409
    await set_upload_status(
        db_session, admin.firm_id, uuid.UUID(upload_id), UploadStatus.NEEDS_PASSWORD
    )
    resp = await client.post(
        f"/api/uploads/{upload_id}/unlock", json={"password": "x"}, headers=admin.headers
    )
    assert resp.status_code == 409


async def test_needs_attention_count(
    client: AsyncClient, db_session: AsyncSession, storage: InMemoryStorage, admin: AuthedUser
) -> None:
    engagement_id, _ = await _ingested(
        client, db_session, storage, admin, encrypt_pdf(make_pdf(1), user_password=PASSWORD)
    )
    resp = await client.get(f"/api/engagements/{engagement_id}", headers=admin.headers)
    assert resp.json()["counts"]["uploads_needing_attention"] == 1
    assert resp.json()["status"] == "processing"


# --- delete --------------------------------------------------------------------


async def test_admin_deletes_upload_and_everything_derived(
    client: AsyncClient, db_session: AsyncSession, storage: InMemoryStorage, admin: AuthedUser
) -> None:
    engagement_id, upload_id = await _ingested(
        client, db_session, storage, admin, make_pdf(2), name="wrong-client-name.pdf"
    )
    uid = uuid.UUID(upload_id)
    pages = list(await list_pages_by_upload(db_session, admin.firm_id, uid))
    doc = Document(
        firm_id=admin.firm_id,
        engagement_id=uuid.UUID(engagement_id),
        doc_type=DocType.W2,
        page_ids=[str(p.id) for p in pages],
    )
    db_session.add(doc)
    await db_session.flush()
    field = Field(
        firm_id=admin.firm_id,
        document_id=doc.id,
        field_key="wages",
        value_raw="1",
        confidence=1,
        source_page_id=pages[0].id,
    )
    db_session.add(field)
    await db_session.flush()
    flag = Flag(
        firm_id=admin.firm_id,
        engagement_id=uuid.UUID(engagement_id),
        rule_key="r",
        severity=FlagSeverity.ERROR,
        message="m",
        related_field_ids=[str(field.id)],
    )
    db_session.add(flag)
    await db_session.flush()
    ids = (doc.id, field.id, flag.id, [p.id for p in pages])
    assert storage.objects

    resp = await client.delete(f"/api/uploads/{upload_id}", headers=admin.headers)

    assert resp.status_code == 204
    assert storage.objects == {}
    assert await db_session.get(Upload, uid) is None
    assert await db_session.get(Document, ids[0]) is None
    assert await db_session.get(Field, ids[1]) is None
    assert await db_session.get(Flag, ids[2]) is None
    for page_id in ids[3]:
        assert await db_session.get(Page, page_id) is None
    [entry] = [
        e for e in await list_audit_log(db_session, admin.firm_id) if e.action == "delete_upload"
    ]
    assert entry.entity_id == uid
    assert entry.user_id == admin.user_id
    assert "wrong-client-name" not in repr(entry.before)
    assert entry.before is not None and entry.before["page_count"] == 2
    engagement = await get_engagement(db_session, admin.firm_id, uuid.UUID(engagement_id))
    assert engagement is not None and engagement.status is EngagementStatus.INTAKE


async def test_delete_upload_admin_only_and_blocked_when_complete(
    client: AsyncClient, db_session: AsyncSession, storage: InMemoryStorage, admin: AuthedUser
) -> None:
    preparer = await make_preparer(client, admin)
    engagement_id, upload_id = await _ingested(
        client, db_session, storage, admin, make_png(), "a.png"
    )
    assert (
        await client.delete(f"/api/uploads/{upload_id}", headers=preparer.headers)
    ).status_code == 403
    await set_engagement_status(
        db_session, admin.firm_id, uuid.UUID(engagement_id), EngagementStatus.COMPLETE
    )
    assert (
        await client.delete(f"/api/uploads/{upload_id}", headers=admin.headers)
    ).status_code == 409
    assert await get_upload(db_session, admin.firm_id, uuid.UUID(upload_id)) is not None


# --- pages ---------------------------------------------------------------------


async def test_list_pages_and_image(
    client: AsyncClient, db_session: AsyncSession, storage: InMemoryStorage, admin: AuthedUser
) -> None:
    engagement_id, upload_id = await _ingested(client, db_session, storage, admin, make_pdf(2))
    [other] = await upload_files(client, admin, engagement_id, [("b.png", make_png())])
    await run_ingest(db_session, admin.firm_id, uuid.UUID(other["id"]), storage)

    resp = await client.get(f"/api/engagements/{engagement_id}/pages", headers=admin.headers)
    assert resp.status_code == 200
    assert len(resp.json()) == 3
    resp = await client.get(
        f"/api/engagements/{engagement_id}/pages?upload_id={upload_id}", headers=admin.headers
    )
    pages = resp.json()
    assert [p["page_number"] for p in pages] == [1, 2]
    assert set(pages[0]) == {
        "id",
        "upload_id",
        "page_number",
        "status",
        "doc_type",
        "tax_year_detected",
        "payer_hint",
        "is_continuation",
        "classify_confidence",
        "quality_score",
        "rotation_applied",
    }
    assert pages[0]["status"] == "ready"

    resp = await client.get(f"/api/pages/{pages[0]['id']}/image", headers=admin.headers)
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    assert "no-store" in resp.headers["cache-control"]
    assert Image.open(io.BytesIO(resp.content)).size == (1700, 2200)
    assert (await client.get(f"/api/pages/{pages[0]['id']}/image")).status_code == 401


async def test_patch_page_doc_type_and_rotation(
    client: AsyncClient,
    db_session: AsyncSession,
    storage: InMemoryStorage,
    admin: AuthedUser,
    enqueued,
) -> None:
    engagement_id, upload_id = await _ingested(client, db_session, storage, admin, make_pdf(2))
    [_, page] = (
        await client.get(f"/api/engagements/{engagement_id}/pages", headers=admin.headers)
    ).json()
    url = f"/api/pages/{page['id']}"
    text_before = storage.get_bytes(
        page_text_key(admin.firm_id, uuid.UUID(engagement_id), uuid.UUID(page["id"]))
    )

    resp = await client.patch(url, json={"doc_type": "1099-INT"}, headers=admin.headers)
    assert resp.status_code == 200
    assert resp.json()["doc_type"] == "1099-INT"
    assert resp.json()["classify_confidence"] == 1.0
    assert [j.func.__name__ for j in enqueued][-1] == "assemble_job"
    assert enqueued[-1].args == (str(admin.firm_id), upload_id)
    reassembles = len(enqueued)

    resp = await client.patch(url, json={"rotation": 90}, headers=admin.headers)
    assert resp.status_code == 200
    assert resp.json()["rotation_applied"] == 90
    assert len(enqueued) == reassembles  # rotation alone doesn't re-assemble
    image = await client.get(f"{url}/image", headers=admin.headers)
    assert Image.open(io.BytesIO(image.content)).size == (2200, 1700)
    # The text layer is untouched by rotation.
    assert (
        storage.get_bytes(
            page_text_key(admin.firm_id, uuid.UUID(engagement_id), uuid.UUID(page["id"]))
        )
        == text_before
    )

    resp = await client.patch(url, json={"rotation": 0}, headers=admin.headers)
    image = await client.get(f"{url}/image", headers=admin.headers)
    assert Image.open(io.BytesIO(image.content)).size == (1700, 2200)

    entries = [
        e for e in await list_audit_log(db_session, admin.firm_id) if e.entity_type == "page"
    ]
    assert [(e.action, e.before, e.after) for e in entries] == [
        ("page_doc_type_change", {"doc_type": None}, {"doc_type": "1099-INT"}),
        ("page_rotate", {"rotation": 0}, {"rotation": 90}),
        ("page_rotate", {"rotation": 90}, {"rotation": 0}),
    ]


@pytest.mark.parametrize(
    "payload",
    [{"rotation": 45}, {"doc_type": "W-9"}, {"doc_type": "W2", "firm_id": str(uuid.uuid4())}],
)
async def test_patch_page_validation(
    client: AsyncClient,
    db_session: AsyncSession,
    storage: InMemoryStorage,
    admin: AuthedUser,
    payload: dict,
) -> None:
    engagement_id, _ = await _ingested(client, db_session, storage, admin, make_png(), "a.png")
    [page] = (
        await client.get(f"/api/engagements/{engagement_id}/pages", headers=admin.headers)
    ).json()
    resp = await client.patch(f"/api/pages/{page['id']}", json=payload, headers=admin.headers)
    assert resp.status_code == 422


async def test_patch_page_blocked_on_complete_engagement(
    client: AsyncClient, db_session: AsyncSession, storage: InMemoryStorage, admin: AuthedUser
) -> None:
    engagement_id, _ = await _ingested(client, db_session, storage, admin, make_png(), "a.png")
    [page] = (
        await client.get(f"/api/engagements/{engagement_id}/pages", headers=admin.headers)
    ).json()
    await set_engagement_status(
        db_session, admin.firm_id, uuid.UUID(engagement_id), EngagementStatus.COMPLETE
    )
    resp = await client.patch(
        f"/api/pages/{page['id']}", json={"doc_type": "W2"}, headers=admin.headers
    )
    assert resp.status_code == 409


# --- cross-firm ----------------------------------------------------------------


async def test_cross_firm_upload_and_page_routes_404(
    client: AsyncClient,
    db_session: AsyncSession,
    storage: InMemoryStorage,
    admin: AuthedUser,
    other_firm_admin: AuthedUser,
    enqueued: list[EnqueuedJob],
) -> None:
    engagement_id, upload_id = await _ingested(client, db_session, storage, admin, make_pdf(1))
    [page] = (
        await client.get(f"/api/engagements/{engagement_id}/pages", headers=admin.headers)
    ).json()
    h = other_firm_admin.headers
    enqueued.clear()

    async def status_of(method: str, url: str, **kwargs) -> int:
        return (await client.request(method, url, headers=h, **kwargs)).status_code

    png = [("files", ("a.png", make_png(), "image/png"))]
    assert await status_of("POST", f"/api/engagements/{engagement_id}/uploads", files=png) == 404
    assert await status_of("GET", f"/api/engagements/{engagement_id}/uploads") == 404
    assert await status_of("GET", f"/api/engagements/{engagement_id}/pages") == 404
    assert await status_of("GET", f"/api/pages/{page['id']}/image") == 404
    assert await status_of("PATCH", f"/api/pages/{page['id']}", json={"doc_type": "W2"}) == 404
    assert await status_of("POST", f"/api/uploads/{upload_id}/retry") == 404
    assert (
        await status_of("POST", f"/api/uploads/{upload_id}/unlock", json={"password": "x"}) == 404
    )
    assert await status_of("DELETE", f"/api/uploads/{upload_id}") == 404
    # The other firm's admin can't use its own engagement to read ours either.
    own_engagement = await create_engagement(client, other_firm_admin)
    resp = await client.get(
        f"/api/engagements/{own_engagement}/pages?upload_id={upload_id}", headers=h
    )
    assert resp.json() == []
    assert enqueued == []
    assert await get_upload(db_session, admin.firm_id, uuid.UUID(upload_id)) is not None
