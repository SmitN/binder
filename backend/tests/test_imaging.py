import io

import pytest
from app.services import imaging
from app.services.imaging import FileKind
from PIL import Image
from pypdf import PdfWriter

from tests.intake_helpers import (
    PASSWORD,
    encode,
    encrypt_pdf,
    make_heic,
    make_jpeg,
    make_pdf,
    make_png,
    make_tiff,
    text_image,
)


def _open(png: bytes) -> Image.Image:
    return Image.open(io.BytesIO(png))


@pytest.mark.parametrize(
    ("builder", "kind"),
    [
        (lambda: make_pdf(1), FileKind.PDF),
        (make_png, FileKind.PNG),
        (make_jpeg, FileKind.JPEG),
        (make_tiff, FileKind.TIFF),
        (make_heic, FileKind.HEIC),
    ],
)
def test_detect_kind_by_magic_bytes(builder, kind) -> None:
    assert imaging.detect_kind(builder()) is kind


@pytest.mark.parametrize(
    "data", [b"", b"hello world", b"PK\x03\x04zipfile", b"GIF89a....", b"<html>%PDF-".rjust(2000)]
)
def test_detect_kind_rejects_everything_else(data: bytes) -> None:
    assert imaging.detect_kind(data) is None


def test_detect_kind_tolerates_junk_before_pdf_header() -> None:
    assert imaging.detect_kind(b"\r\n" + make_pdf(1)) is FileKind.PDF


def test_split_pdf_renders_each_page_at_200_dpi_with_text_layer() -> None:
    pages = imaging.split_to_pages(make_pdf(3), FileKind.PDF)

    assert len(pages) == 3
    for number, page in enumerate(pages, start=1):
        image = _open(page.png)
        assert image.format == "PNG"
        assert image.size == (1700, 2200)  # letter at 200 DPI
        assert f"page {number}" in page.text
        assert page.rotation_applied == 0
        assert 0.0 <= page.quality_score <= 1.0


@pytest.mark.parametrize("builder", [make_png, make_jpeg, make_heic])
def test_single_frame_images_become_one_page(builder) -> None:
    pages = imaging.split_to_pages(builder(), imaging.detect_kind(builder()))
    assert len(pages) == 1
    assert _open(pages[0].png).format == "PNG"
    assert pages[0].text == ""


def test_multi_frame_tiff_becomes_multiple_pages() -> None:
    assert len(imaging.split_to_pages(make_tiff(3), FileKind.TIFF)) == 3


def test_large_images_are_downscaled() -> None:
    big = encode(text_image((3000, 4000)), "PNG")
    page = imaging.split_to_pages(big, FileKind.PNG)[0]
    assert max(_open(page.png).size) <= imaging.MAX_IMAGE_LONG_SIDE


def test_jpeg_exif_orientation_is_applied() -> None:
    image = text_image((600, 400))
    exif = Image.Exif()
    exif[0x0112] = 6  # stored rotated: display needs 90 degrees clockwise
    data = encode(image, "JPEG", exif=exif.tobytes())
    page = imaging.split_to_pages(data, FileKind.JPEG)[0]
    assert _open(page.png).size == (400, 600)


def test_encrypted_pdf_raises() -> None:
    data = encrypt_pdf(make_pdf(1), user_password=PASSWORD)
    assert imaging.is_encrypted_pdf(data)
    with pytest.raises(imaging.EncryptedPDFError):
        imaging.split_to_pages(data, FileKind.PDF)


def test_owner_password_only_pdf_opens_without_password() -> None:
    data = encrypt_pdf(make_pdf(2), user_password="")
    assert not imaging.is_encrypted_pdf(data)
    pages = imaging.split_to_pages(data, FileKind.PDF)
    assert len(pages) == 2
    assert "page 1" in pages[0].text


def test_decrypt_pdf() -> None:
    data = encrypt_pdf(make_pdf(1), user_password=PASSWORD)
    with pytest.raises(imaging.EncryptedPDFError):
        imaging.decrypt_pdf(data, "nope")
    decrypted = imaging.decrypt_pdf(data, PASSWORD)
    assert not imaging.is_encrypted_pdf(decrypted)
    assert len(imaging.split_to_pages(decrypted, FileKind.PDF)) == 1


def test_corrupt_files_raise_imaging_error() -> None:
    with pytest.raises(imaging.ImagingError):
        imaging.split_to_pages(b"%PDF-1.7 garbage", FileKind.PDF)
    with pytest.raises(imaging.ImagingError):
        imaging.split_to_pages(b"\x89PNG\r\n\x1a\n garbage", FileKind.PNG)


def test_orientation_is_detected_for_sideways_scans() -> None:
    # Render a real text page, then turn it 90 degrees counter-clockwise as a
    # sideways scan would be: OSD should rotate it 90 clockwise back upright.
    upright = imaging.split_to_pages(make_pdf(1), FileKind.PDF)[0]
    sideways = encode(_open(upright.png).rotate(90, expand=True), "PNG")

    page = imaging.split_to_pages(sideways, FileKind.PNG)[0]

    assert page.rotation_applied == 90
    assert _open(page.png).size == (1700, 2200)


def test_orientation_failure_falls_back_to_zero() -> None:
    blank = Image.new("RGB", (800, 1000), "white")
    assert imaging.detect_rotation(blank) == 0


def test_quality_score_is_deterministic_and_ranks_blur_lower() -> None:
    sharp = text_image()
    blurry = sharp.resize((150, 200)).resize(sharp.size)
    assert imaging.quality_score(sharp) == imaging.quality_score(sharp.copy())
    assert imaging.quality_score(blurry) < imaging.quality_score(sharp)
    assert imaging.quality_score(Image.new("RGB", (800, 1000), "white")) < 0.2


@pytest.mark.parametrize(
    ("rotation", "size"), [(0, (1700, 2200)), (90, (2200, 1700)), (180, (1700, 2200))]
)
def test_render_page_applies_absolute_rotation(rotation: int, size: tuple[int, int]) -> None:
    page = imaging.render_page(make_pdf(2), FileKind.PDF, 2, rotation)
    assert page.rotation_applied == rotation
    assert _open(page.png).size == size


def test_render_page_rejects_bad_input() -> None:
    with pytest.raises(ValueError):
        imaging.render_page(make_png(), FileKind.PNG, 1, 45)
    with pytest.raises(imaging.ImagingError):
        imaging.render_page(make_png(), FileKind.PNG, 2, 0)


def test_oversized_pdf_page_renders_within_the_pixel_cap() -> None:
    """A tiny PDF with a 60x60 inch page must not become a gigapixel render
    (security review H3)."""
    writer = PdfWriter()
    writer.add_blank_page(width=60 * 72, height=60 * 72)
    buffer = io.BytesIO()
    writer.write(buffer)
    [page] = imaging.split_to_pages(buffer.getvalue(), imaging.FileKind.PDF)
    image = Image.open(io.BytesIO(page.png))
    assert max(image.size) <= imaging.MAX_IMAGE_LONG_SIDE


def test_too_many_pages_is_rejected(monkeypatch) -> None:
    monkeypatch.setattr(imaging, "MAX_PAGES", 2)
    writer = PdfWriter()
    for _ in range(3):
        writer.add_blank_page(width=612, height=792)
    buffer = io.BytesIO()
    writer.write(buffer)
    with pytest.raises(imaging.ImagingError):
        imaging.split_to_pages(buffer.getvalue(), imaging.FileKind.PDF)
