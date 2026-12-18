"""Builders and API helpers for the intake tests. Files are generated in code: no
binary fixtures in the repo."""

import io
import uuid
from typing import Any

import pikepdf
from httpx import AsyncClient
from PIL import Image, ImageDraw
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from tests.conftest import AuthedUser

PASSWORD = "correct horse battery staple"


def make_pdf(pages: int = 3, *, lines: int = 30) -> bytes:
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=letter)
    for number in range(1, pages + 1):
        pdf.setFont("Helvetica", 14)
        pdf.drawString(72, 740, f"Form W-2 Wage and Tax Statement page {number}")
        for i in range(lines):
            pdf.drawString(72, 710 - i * 18, f"Box {i} employer identification number {number}")
        pdf.showPage()
    pdf.save()
    return buf.getvalue()


def encrypt_pdf(data: bytes, *, user_password: str, owner_password: str = "owner") -> bytes:  # noqa: S107
    out = io.BytesIO()
    with pikepdf.open(io.BytesIO(data)) as pdf:
        pdf.save(out, encryption=pikepdf.Encryption(user=user_password, owner=owner_password))
    return out.getvalue()


def text_image(size: tuple[int, int] = (1200, 1600)) -> Image.Image:
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    for i in range(0, size[1] - 40, 40):
        draw.rectangle((60, i + 10, size[0] - 60 - (i % 300), i + 24), fill="black")
    return image


def encode(image: Image.Image, fmt: str, **kwargs: Any) -> bytes:
    out = io.BytesIO()
    image.save(out, format=fmt, **kwargs)
    return out.getvalue()


def make_png() -> bytes:
    return encode(text_image(), "PNG")


def make_jpeg() -> bytes:
    return encode(text_image(), "JPEG", quality=85)


def make_tiff(frames: int = 2) -> bytes:
    images = [text_image((800, 1000)) for _ in range(frames)]
    return encode(images[0], "TIFF", save_all=True, append_images=images[1:])


def make_heic() -> bytes:
    from pillow_heif import register_heif_opener

    register_heif_opener()
    return encode(text_image((640, 800)), "HEIF", quality=80)


async def create_client(client: AsyncClient, user: AuthedUser, name: str = "Pat Doe") -> str:
    resp = await client.post("/api/clients", json={"display_name": name}, headers=user.headers)
    assert resp.status_code == 201, resp.text
    return str(resp.json()["id"])


async def create_engagement(
    client: AsyncClient, user: AuthedUser, *, tax_year: int = 2025, name: str = "Pat Doe"
) -> str:
    client_id = await create_client(client, user, name)
    resp = await client.post(
        f"/api/clients/{client_id}/engagements", json={"tax_year": tax_year}, headers=user.headers
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["id"])


async def upload_files(
    client: AsyncClient,
    user: AuthedUser,
    engagement_id: str,
    files: list[tuple[str, bytes]],
) -> list[dict[str, Any]]:
    resp = await client.post(
        f"/api/engagements/{engagement_id}/uploads",
        files=[("files", (name, data, "application/octet-stream")) for name, data in files],
        headers=user.headers,
    )
    assert resp.status_code == 201, resp.text
    body: list[dict[str, Any]] = resp.json()
    return body


async def make_preparer(client: AsyncClient, admin: AuthedUser) -> AuthedUser:
    email = f"prep-{uuid.uuid4().hex[:8]}@example.com"
    resp = await client.post(
        "/api/users/invite", json={"email": email, "role": "preparer"}, headers=admin.headers
    )
    assert resp.status_code == 201, resp.text
    resp = await client.post(
        "/api/users/accept-invite", json={"token": resp.json()["token"], "password": PASSWORD}
    )
    assert resp.status_code == 201, resp.text
    import jwt

    token = resp.json()["access_token"]
    claims = jwt.decode(token, options={"verify_signature": False})
    return AuthedUser(uuid.UUID(claims["firm_id"]), uuid.UUID(claims["sub"]), token)
