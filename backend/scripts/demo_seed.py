"""Seed a demo firm and push synthetic sample documents through the full pipeline.

    make demo-seed            (docker compose)
    python -m scripts.demo_seed   (inside the backend container / a dev venv)

What it creates (idempotent: if the demo user already exists it only prints the
login):
  * firm "Demo CPA Firm" with admin demo@example.com
  * client "Jordan & Casey Rivera (SAMPLE)"
  * a **2024** engagement: W-2, two 1099-INTs; every field verified, engagement
    complete. It's the prior year the 2025 checklist is copied from.
  * a **2025** engagement in review with:
      - shoebox.pdf: W-2 (Box 4 deliberately != 6.2% of Box 3, so a flag shows),
        1099-INT, a blank page, 1099-DIV
      - brokerage-1099-B.pdf: two-page 1099-B (page 2 is a continuation)
      - mortgage-1098.pdf
      - consulting-1099-NEC.pdf: encrypted (unlock it in the UI with the printed
        password to show the needs_password flow)
      - expected documents copied from 2024, so the missing "SAMPLE OLD SAVINGS
        CO" 1099-INT shows up as an expected_missing warning.

Every document is clearly synthetic ("SAMPLE — NOT A REAL TAX DOCUMENT").

It drives the real HTTP API in-process (httpx + ASGI) so the demo data is created
exactly the way the product creates it; background jobs are captured and run inline
(ingest, then classify -> assemble -> extract -> validate) instead of going through
Redis. It uses the configured storage and LLM_PROVIDER: with "fake" it runs offline;
with "anthropic" it makes real, billed API calls.
"""

import asyncio
import io
import sys
from collections.abc import Callable
from typing import Any
from uuid import UUID

import pikepdf
from app import queue as app_queue
from app.db import async_session_factory
from app.devtools import synthetic_docs as docs
from app.jobs.ingest import run_ingest
from app.main import app
from app.models.enums import DocType, UserRole
from app.repos.firms import create_firm
from app.repos.users import create_user, get_user_by_email
from app.services.auth import hash_password
from app.services.llm import get_llm
from app.services.pipeline_runner import run_pipeline_inline
from app.services.storage import get_storage
from httpx import ASGITransport, AsyncClient

DEMO_EMAIL = "demo@example.com"
DEMO_PASSWORD = "binder-demo-2025"  # noqa: S105  public demo credential, printed on purpose
DEMO_FIRM = "Demo CPA Firm"
DEMO_CLIENT = "Jordan & Casey Rivera (SAMPLE)"
UNLOCK_PASSWORD = "sample-unlock"  # noqa: S105  password of the synthetic encrypted PDF

_jobs: list[tuple[Callable[..., Any], tuple[str, ...]]] = []


def _capture(func: Callable[..., Any], *args: str) -> None:
    _jobs.append((func, args))


def _encrypt(pdf: bytes, password: str) -> bytes:
    out = io.BytesIO()
    with pikepdf.open(io.BytesIO(pdf)) as src:
        src.save(out, encryption=pikepdf.Encryption(user=password, owner=password + "-owner"))
    return out.getvalue()


async def _ensure_demo_user() -> bool:
    """Create the demo firm + admin directly (works with ALLOW_SIGNUP=false).
    Returns False if it already existed."""
    async with async_session_factory() as session:
        if await get_user_by_email(session, DEMO_EMAIL) is not None:
            return False
        firm = await create_firm(session, name=DEMO_FIRM)
        await create_user(
            session,
            firm.id,
            email=DEMO_EMAIL,
            password_hash=hash_password(DEMO_PASSWORD),
            role=UserRole.ADMIN,
        )
        await session.commit()
        return True


class Demo:
    def __init__(self, http: AsyncClient, headers: dict[str, str], firm_id: str) -> None:
        self.http = http
        self.headers = headers
        self.firm_id = firm_id

    async def call(self, method: str, url: str, **kwargs: Any) -> Any:
        resp = await self.http.request(method, url, headers=self.headers, **kwargs)
        if resp.status_code >= 400:
            raise RuntimeError(f"{method} {url} -> {resp.status_code}: {resp.text}")
        return resp.json() if resp.content else None

    async def upload(self, engagement_id: str, files: list[tuple[str, bytes]]) -> None:
        """Upload through the API, then run the captured ingest jobs and the rest of
        the pipeline inline, the same stages the RQ worker would run."""
        _jobs.clear()
        uploads = await self.call(
            "POST",
            f"/api/engagements/{engagement_id}/uploads",
            files=[("files", (name, data, "application/octet-stream")) for name, data in files],
        )
        storage = get_storage()
        llm = get_llm()
        for upload in uploads:
            firm_id, upload_id = UUID(self.firm_id), UUID(upload["id"])
            async with async_session_factory() as session:
                status = await run_ingest(session, firm_id, upload_id, storage)
                if status is not None and status.value == "processed":
                    await run_pipeline_inline(session, firm_id, upload_id, storage, llm)
                await session.commit()

    async def verify_everything(self, engagement_id: str) -> None:
        for doc in await self.call("GET", f"/api/engagements/{engagement_id}/documents"):
            detail = await self.call("GET", f"/api/documents/{doc['id']}")
            for field in detail["fields"]:
                if field["verified_at"] is None:
                    await self.call(
                        "PATCH", f"/api/fields/{field['id']}", json={"action": "verify"}
                    )


async def seed() -> int:
    created = await _ensure_demo_user()
    if not created:
        _print_login(already=True)
        return 0

    app_queue.enqueue = _capture  # jobs run inline below, never via Redis
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://demo") as http:
        resp = await http.post(
            "/api/auth/login", json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD}
        )
        resp.raise_for_status()
        headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
        me = (await http.get("/api/auth/me", headers=headers)).json()
        demo = Demo(http, headers, me["firm_id"])

        client = await demo.call("POST", "/api/clients", json={"display_name": DEMO_CLIENT})
        prior = await demo.call(
            "POST", f"/api/clients/{client['id']}/engagements", json={"tax_year": 2024}
        )
        current = await demo.call(
            "POST", f"/api/clients/{client['id']}/engagements", json={"tax_year": 2025}
        )

        print("Seeding 2024 (prior year) ...")
        await demo.upload(
            prior["id"],
            [
                (
                    "2024-documents.pdf",
                    docs.combine_pdfs(
                        docs.make_w2(tax_year=2024),
                        docs.make_1099_int(tax_year=2024),
                        docs.make_1099_int(
                            tax_year=2024,
                            payer_name="SAMPLE OLD SAVINGS CO",
                            payer_tin="12-3456799",
                            interest_income="42.17",
                        ),
                    ),
                )
            ],
        )
        await demo.verify_everything(prior["id"])
        await demo.call("PATCH", f"/api/engagements/{prior['id']}", json={"status": "complete"})

        print("Seeding 2025 (current year) ...")
        await demo.call(
            "POST", f"/api/engagements/{current['id']}/expected-documents/from-prior-year"
        )
        await demo.upload(
            current["id"],
            [
                (
                    "shoebox.pdf",
                    docs.combine_pdfs(
                        # Box 4 should be 6.2% of 55,000.00 = 3,410.00
                        docs.make_w2(ss_tax="2,950.00"),
                        docs.make_1099_int(),
                        docs.make_blank_page(),
                        docs.make_1099_div(),
                    ),
                ),
                ("brokerage-1099-B.pdf", docs.make_1099_b(with_continuation=True)),
                ("mortgage-1098.pdf", docs.make_form(DocType.FORM_1098)),
                (
                    "consulting-1099-NEC.pdf",
                    _encrypt(docs.make_1099_nec(), UNLOCK_PASSWORD),
                ),
            ],
        )
        detail = await demo.call("GET", f"/api/engagements/{current['id']}")

    print(
        f"2025 engagement: status={detail['status']} "
        f"documents={detail['counts']['documents']} open_flags={detail['counts']['open_flags']} "
        f"needing_attention={detail['counts']['uploads_needing_attention']}"
    )
    _print_login(already=False, engagement_id=current["id"])
    return 0


def _print_login(*, already: bool, engagement_id: str | None = None) -> None:
    print("Demo data already present." if already else "Demo data created.")
    print(f"  Sign in at http://localhost:3000/login as {DEMO_EMAIL} / {DEMO_PASSWORD}")
    if engagement_id:
        print(f"  2025 engagement: http://localhost:3000/engagements/{engagement_id}")
    print(f"  Encrypted upload password (consulting-1099-NEC.pdf): {UNLOCK_PASSWORD}")


if __name__ == "__main__":
    sys.exit(asyncio.run(seed()))
