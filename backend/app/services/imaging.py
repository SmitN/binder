"""Upload → page images. Pure functions over bytes: no DB, no storage, no logging of
content (CLAUDE.md principle 5).

* :func:`detect_kind` sniffs magic bytes; the client's filename and MIME are ignored.
* :func:`split_to_pages` turns an upload into rendered pages (PNG + text layer +
  orientation + quality), one per PDF page / image frame.
* :func:`render_page` re-renders a single page from the original at a fixed
  rotation (manual rotation from the review screen).

Rotation convention everywhere: degrees **clockwise** applied to the page as it
renders from the source (0/90/180/270). ``pages.rotation_applied`` stores it.
"""

import io
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum

import cv2
import numpy as np
import pikepdf
import pytesseract
from pdf2image import convert_from_bytes, pdfinfo_from_bytes
from PIL import Image, ImageOps, ImageSequence
from pillow_heif import register_heif_opener
from pypdf import PdfReader

register_heif_opener()

PDF_RENDER_DPI = 200
# Phone photos can be 4000px+; anything past roughly letter-at-200-DPI only costs
# storage and LLM tokens without helping legibility.
MAX_IMAGE_LONG_SIDE = 2400
# Bounds on what one upload may cost the shared worker. A tax packet is rarely past
# 100 pages; a 60x60 inch page at 200 DPI is a ~144 Mpx render (security review H3).
MAX_PAGES = 300
VALID_ROTATIONS = (0, 90, 180, 270)
# Below this OSD confidence the guess is noise (blank or sparse pages).
OSD_MIN_CONFIDENCE = 2.0
# Pages whose PDF text layer has at least this many characters are born-digital and
# render upright; skipping OSD for them saves ~1s of tesseract per page.
TEXT_LAYER_UPRIGHT_CHARS = 50


class FileKind(StrEnum):
    PDF = "pdf"
    PNG = "png"
    JPEG = "jpeg"
    HEIC = "heic"
    TIFF = "tiff"


MIME_BY_KIND: dict[FileKind, str] = {
    FileKind.PDF: "application/pdf",
    FileKind.PNG: "image/png",
    FileKind.JPEG: "image/jpeg",
    FileKind.HEIC: "image/heic",
    FileKind.TIFF: "image/tiff",
}

EXTENSION_BY_KIND: dict[FileKind, str] = {
    FileKind.PDF: ".pdf",
    FileKind.PNG: ".png",
    FileKind.JPEG: ".jpg",
    FileKind.HEIC: ".heic",
    FileKind.TIFF: ".tiff",
}

_HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}


class ImagingError(Exception):
    """The file claims a supported type but can't be decoded."""


class EncryptedPDFError(ImagingError):
    """The PDF needs a password to open."""


@dataclass(frozen=True)
class RenderedPage:
    png: bytes
    text: str
    rotation_applied: int
    quality_score: float


def detect_kind(data: bytes) -> FileKind | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return FileKind.PNG
    if data.startswith(b"\xff\xd8\xff"):
        return FileKind.JPEG
    if data.startswith((b"II*\x00", b"MM\x00*")):
        return FileKind.TIFF
    if len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in _HEIF_BRANDS:
        return FileKind.HEIC
    # The PDF spec tolerates junk before the header; readers accept it in the
    # first 1024 bytes, so we do too.
    if b"%PDF-" in data[:1024]:
        return FileKind.PDF
    return None


def is_encrypted_pdf(data: bytes) -> bool:
    try:
        with pikepdf.open(io.BytesIO(data)):
            return False
    except pikepdf.PasswordError:
        return True


def decrypt_pdf(data: bytes, password: str) -> bytes:
    """Return an unencrypted copy. Raises :class:`EncryptedPDFError` on a wrong
    password. The password is used only here and never persisted."""
    try:
        with pikepdf.open(io.BytesIO(data), password=password) as pdf:
            out = io.BytesIO()
            pdf.save(out)
            return out.getvalue()
    except pikepdf.PasswordError:
        raise EncryptedPDFError("wrong password") from None
    except pikepdf.PdfError as exc:
        raise ImagingError("unreadable pdf") from exc


def split_to_pages(data: bytes, kind: FileKind) -> list[RenderedPage]:
    if kind is FileKind.PDF:
        return _split_pdf(data)
    return [_finish_page(frame, text="") for frame in _image_frames(data)]


def render_page(data: bytes, kind: FileKind, page_number: int, rotation: int) -> RenderedPage:
    """Re-render one page (1-based) from the original upload at an explicit clockwise
    rotation, bypassing orientation detection."""
    if rotation not in VALID_ROTATIONS:
        raise ValueError("rotation must be 0, 90, 180 or 270")
    if kind is FileKind.PDF:
        pdf = _open_pdf(data)
        reader = PdfReader(io.BytesIO(pdf))
        if not 1 <= page_number <= len(reader.pages):
            raise ImagingError("page number out of range")
        image = _render_pdf_page(pdf, page_number, _render_dpi(reader, page_number - 1))
    else:
        frames = list(_image_frames(data))
        if not 1 <= page_number <= len(frames):
            raise ImagingError("page number out of range")
        image = frames[page_number - 1]
    rotated = _rotate_clockwise(image, rotation)
    return RenderedPage(
        png=_to_png(rotated),
        text="",
        rotation_applied=rotation,
        quality_score=quality_score(rotated),
    )


def quality_score(image: Image.Image) -> float:
    """Deterministic 0–1 legibility score: sharpness (variance of the Laplacian),
    contrast (grey-level spread) and resolution. Computed at a fixed working width so
    the same page scores the same regardless of the source's pixel count."""
    grey = np.asarray(image.convert("L"))
    height, width = grey.shape
    if width == 0 or height == 0:
        return 0.0
    work_width = 1000
    work = cv2.resize(grey, (work_width, max(1, round(height * work_width / width))))
    sharpness = min(1.0, float(cv2.Laplacian(work, cv2.CV_64F).var()) / 500.0)
    contrast = min(1.0, float(work.std()) / 60.0)
    resolution = min(1.0, min(width, height) / 1200.0)
    return round(0.5 * sharpness + 0.3 * contrast + 0.2 * resolution, 4)


def detect_rotation(image: Image.Image) -> int:
    """Clockwise degrees that make the page upright, via tesseract OSD. Best-effort:
    any failure (blank page, too little text, tesseract missing) → 0."""
    try:
        osd = pytesseract.image_to_osd(image, output_type=pytesseract.Output.DICT)
        rotate = int(osd.get("rotate", 0)) % 360
        confidence = float(osd.get("orientation_conf", 0.0))
    except Exception:
        return 0
    if rotate not in VALID_ROTATIONS or confidence < OSD_MIN_CONFIDENCE:
        return 0
    return rotate


# --- internals ---------------------------------------------------------------


def _open_pdf(data: bytes) -> bytes:
    """Validate the PDF and return bytes every downstream reader can open: PDFs
    encrypted with only an owner password open without one, but are re-saved
    unencrypted so pypdf and poppler don't each have to handle the encryption."""
    try:
        with pikepdf.open(io.BytesIO(data)) as pdf:
            if not pdf.is_encrypted:
                return data
            out = io.BytesIO()
            pdf.save(out)
            return out.getvalue()
    except pikepdf.PasswordError as exc:
        raise EncryptedPDFError("pdf requires a password") from exc
    except pikepdf.PdfError as exc:
        raise ImagingError("unreadable pdf") from exc


def _split_pdf(data: bytes) -> list[RenderedPage]:
    pdf = _open_pdf(data)
    reader = PdfReader(io.BytesIO(pdf))
    page_count = int(pdfinfo_from_bytes(pdf)["Pages"])
    if page_count > MAX_PAGES:
        raise ImagingError("too many pages")
    pages: list[RenderedPage] = []
    for number in range(1, page_count + 1):
        text = _page_text(reader, number - 1)
        image = _render_pdf_page(pdf, number, _render_dpi(reader, number - 1))
        upright = len("".join(text.split())) >= TEXT_LAYER_UPRIGHT_CHARS
        pages.append(_finish_page(image, text=text, detect_orientation=not upright))
    return pages


def _page_text(reader: PdfReader, index: int) -> str:
    # A malformed content stream shouldn't fail the whole upload: the image is what
    # matters, the text layer is a hint.
    try:
        # Postgres text can't hold NUL; strip it here rather than fail a DB write later.
        return (reader.pages[index].extract_text() or "").replace("\x00", "")
    except Exception:
        return ""


def _render_dpi(reader: PdfReader, index: int) -> int:
    """PDF_RENDER_DPI, lowered so the long side stays within MAX_IMAGE_LONG_SIDE:
    an oversized page must not turn into a gigapixel render before anything can
    check it."""
    try:
        box = reader.pages[index].mediabox
        long_side_pt = max(abs(float(box.width)), abs(float(box.height)))
    except Exception:
        return PDF_RENDER_DPI
    if long_side_pt <= 0:
        return PDF_RENDER_DPI
    return max(1, min(PDF_RENDER_DPI, int(MAX_IMAGE_LONG_SIDE * 72 / long_side_pt)))


def _render_pdf_page(pdf: bytes, page_number: int, dpi: int = PDF_RENDER_DPI) -> Image.Image:
    # One page at a time keeps memory flat for long brokerage packets.
    images = convert_from_bytes(pdf, dpi=dpi, first_page=page_number, last_page=page_number)
    if not images:
        raise ImagingError("page number out of range")
    image: Image.Image = images[0]
    return image.convert("RGB")


def _image_frames(data: bytes) -> Iterator[Image.Image]:
    try:
        source = Image.open(io.BytesIO(data))
        source.load()
    except Exception as exc:
        raise ImagingError("unreadable image") from exc
    for index, frame in enumerate(ImageSequence.Iterator(source)):
        if index >= MAX_PAGES:
            raise ImagingError("too many pages")
        # Camera EXIF orientation is authoritative; apply it before anything else.
        upright = ImageOps.exif_transpose(frame.copy())
        rgb = upright.convert("RGB")
        rgb.thumbnail((MAX_IMAGE_LONG_SIDE, MAX_IMAGE_LONG_SIDE))
        yield rgb


def _finish_page(image: Image.Image, *, text: str, detect_orientation: bool = True) -> RenderedPage:
    rotation = detect_rotation(image) if detect_orientation else 0
    rotated = _rotate_clockwise(image, rotation)
    return RenderedPage(
        png=_to_png(rotated),
        text=text,
        rotation_applied=rotation,
        quality_score=quality_score(rotated),
    )


def _rotate_clockwise(image: Image.Image, degrees: int) -> Image.Image:
    if degrees == 0:
        return image
    # PIL rotates counter-clockwise for positive angles.
    return image.rotate(-degrees, expand=True)


def _to_png(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=False)
    return out.getvalue()
