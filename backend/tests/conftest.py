import os
import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass

import pytest
from app import models  # noqa: F401  ensures all tables are registered on Base.metadata
from app.config import get_settings
from app.db import Base, get_db, make_engine
from app.main import app
from app.models.client import Client
from app.models.document import Document
from app.models.engagement import Engagement
from app.models.enums import DocType, UploadedBy
from app.models.field import Field
from app.models.firm import Firm
from app.models.page import Page
from app.models.upload import Upload
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker


def _test_database_url() -> URL:
    # docker-compose's `test` service sets this directly (see docker-compose.yml
    # and docker/postgres/init-test-db.sh) so tests always hit an isolated
    # database, never dev data. Falls back to deriving a "_test"-suffixed name
    # for any other invocation path.
    override = os.environ.get("TEST_DATABASE_URL")
    if override:
        return make_url(override)
    url = make_url(get_settings().database_url)
    return url.set(database=f"{url.database}_test")


async def _ensure_database_exists(url: URL) -> None:
    maintenance_engine = make_engine(url.set(database="postgres").render_as_string(hide_password=False))
    async with maintenance_engine.connect() as conn:
        conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
        exists = await conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": url.database}
        )
        if not exists:
            await conn.execute(text(f'CREATE DATABASE "{url.database}"'))
    await maintenance_engine.dispose()


@pytest.fixture(scope="session")
async def db_engine() -> AsyncGenerator[AsyncEngine, None]:
    url = _test_database_url()
    await _ensure_database_exists(url)
    engine = make_engine(url.render_as_string(hide_password=False))
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]:
    async with db_engine.connect() as conn:
        transaction = await conn.begin()
        session_factory = async_sessionmaker(bind=conn, expire_on_commit=False)
        session = session_factory()
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()


@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@dataclass
class FirmFixture:
    firm: Firm
    client: Client
    engagement: Engagement
    upload: Upload
    page: Page
    document: Document
    field: Field


async def _build_firm_fixture(session: AsyncSession, name: str) -> FirmFixture:
    firm = Firm(name=name)
    session.add(firm)
    await session.flush()

    client = Client(firm_id=firm.id, display_name=f"{name} Client")
    session.add(client)
    await session.flush()

    engagement = Engagement(firm_id=firm.id, client_id=client.id, tax_year=2025)
    session.add(engagement)
    await session.flush()

    upload = Upload(
        firm_id=firm.id,
        engagement_id=engagement.id,
        uploaded_by=UploadedBy.USER,
        original_filename="w2.pdf",
        s3_key=f"{firm.id}/{engagement.id}/{uuid.uuid4()}",
        mime="application/pdf",
    )
    session.add(upload)
    await session.flush()

    page = Page(
        firm_id=firm.id,
        upload_id=upload.id,
        page_number=1,
        s3_image_key=f"{upload.s3_key}/p1.png",
    )
    session.add(page)
    await session.flush()

    document = Document(
        firm_id=firm.id,
        engagement_id=engagement.id,
        doc_type=DocType.W2,
        page_ids=[str(page.id)],
    )
    session.add(document)
    await session.flush()

    field = Field(
        firm_id=firm.id,
        document_id=document.id,
        field_key="wages",
        value_raw="50000.00",
        confidence=0.95,
        source_page_id=page.id,
    )
    session.add(field)
    await session.flush()

    return FirmFixture(firm, client, engagement, upload, page, document, field)


@pytest.fixture
async def two_firms(db_session: AsyncSession) -> tuple[FirmFixture, FirmFixture]:
    firm_a = await _build_firm_fixture(db_session, "Firm A")
    firm_b = await _build_firm_fixture(db_session, "Firm B")
    return firm_a, firm_b
