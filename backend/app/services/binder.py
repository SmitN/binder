"""Binder PDF: cover, table of contents, flags summary, then one bookmarked section
per doc type holding each document's page images followed by its field summary.

The page plan is computed up front (every page has a fixed row capacity), so the
TOC can print page numbers in a single reportlab pass. Page images are fetched from
storage and drawn one at a time; nothing holds more than one decoded image.
"""

import io
import math
from collections.abc import Callable
from dataclasses import dataclass

from reportlab.lib.colors import Color, black, gray
from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

from app.models.enums import DocType
from app.services.export_bundle import ExportBundle, ExportDocument, ExportField
from app.services.review import mask_value, should_mask
from app.services.storage import Storage, StorageError

PAGE_W, PAGE_H = letter
MARGIN = 54.0
LINE = 15.0
TOC_LINES_PER_PAGE = 40
FLAG_ROWS_PER_PAGE = 32
FIELD_ROWS_PER_PAGE = 34
FONT = "Helvetica"
BOLD = "Helvetica-Bold"


@dataclass(frozen=True)
class _TocEntry:
    title: str
    level: int
    page: int  # 1-based
    key: str


@dataclass(frozen=True)
class _Plan:
    toc_pages: int
    flags_start: int
    flag_pages: int
    doc_start: dict[str, int]  # document id → first page (1-based)
    total: int


def _chunks(count: int, per_page: int) -> int:
    return max(1, math.ceil(count / per_page))


def _field_pages(document: ExportDocument) -> int:
    return _chunks(len(document.fields), FIELD_ROWS_PER_PAGE)


def _plan(bundle: ExportBundle) -> _Plan:
    entry_count = 2 + len(bundle.doc_types()) + len(bundle.documents)
    toc_pages = _chunks(entry_count, TOC_LINES_PER_PAGE)
    flags_start = 2 + toc_pages
    flag_pages = _chunks(len(bundle.flags), FLAG_ROWS_PER_PAGE)
    page = flags_start + flag_pages
    doc_start: dict[str, int] = {}
    for doc_type in bundle.doc_types():
        for document in bundle.documents_of(doc_type):
            doc_start[str(document.id)] = page
            page += len(document.page_image_keys) + _field_pages(document)
    return _Plan(toc_pages, flags_start, flag_pages, doc_start, page - 1)


def _toc(bundle: ExportBundle, plan: _Plan) -> list[_TocEntry]:
    entries = [
        _TocEntry("Table of contents", 0, 2, "toc"),
        _TocEntry("Flags summary", 0, plan.flags_start, "flags"),
    ]
    for doc_type in bundle.doc_types():
        docs = bundle.documents_of(doc_type)
        first = plan.doc_start[str(docs[0].id)]
        entries.append(_TocEntry(f"{doc_type.value} ({len(docs)})", 0, first, _section_key(doc_type)))
        for document in docs:
            entries.append(
                _TocEntry(document.title, 1, plan.doc_start[str(document.id)], f"doc-{document.id}")
            )
    return entries


def _section_key(doc_type: DocType) -> str:
    return f"section-{doc_type.value}"


def _fit(text: str, width: float, font: str = FONT, size: float = 10) -> str:
    if stringWidth(text, font, size) <= width:
        return text
    while text and stringWidth(text + "...", font, size) > width:
        text = text[:-1]
    return text + "..."


class _Writer:
    """Wraps the canvas so every page gets the same footer and watermark."""

    def __init__(self, bundle: ExportBundle, total: int) -> None:
        self.buffer = io.BytesIO()
        self.canvas = Canvas(self.buffer, pagesize=letter)
        self.canvas.setTitle(f"Binder - {bundle.client_display_name} - {bundle.tax_year}")
        self.bundle = bundle
        self.total = total
        self.page = 1

    def end_page(self) -> None:
        c = self.canvas
        c.setFont(FONT, 8)
        c.setFillColor(gray)
        footer = f"{self.bundle.client_display_name} - {self.bundle.tax_year} - {self.bundle.label}"
        c.drawString(MARGIN, 30, _fit(footer, PAGE_W / 2, FONT, 8))
        c.drawRightString(PAGE_W - MARGIN, 30, f"Page {self.page} of {self.total}")
        if not self.bundle.final:
            self._watermark()
        c.showPage()
        self.page += 1

    def _watermark(self) -> None:
        c = self.canvas
        c.saveState()
        c.setFillColor(Color(0.85, 0.1, 0.1, alpha=0.18))
        c.setFont(BOLD, 110)
        c.translate(PAGE_W / 2, PAGE_H / 2)
        c.rotate(45)
        c.drawCentredString(0, -40, "DRAFT")
        c.restoreState()

    def heading(self, text: str, y: float = PAGE_H - MARGIN, size: float = 16) -> float:
        self.canvas.setFillColor(black)
        self.canvas.setFont(BOLD, size)
        self.canvas.drawString(MARGIN, y, _fit(text, PAGE_W - 2 * MARGIN, BOLD, size))
        return y - size - 10

    def text(self, x: float, y: float, value: str, width: float, font: str = FONT) -> None:
        self.canvas.setFont(font, 10)
        self.canvas.drawString(x, y, _fit(value, width, font))

    def bytes(self) -> bytes:
        self.canvas.save()
        return self.buffer.getvalue()


def build_binder(bundle: ExportBundle, storage: Storage) -> bytes:
    plan = _plan(bundle)
    writer = _Writer(bundle, plan.total)
    _cover(writer)
    _toc_pages(writer, _toc(bundle, plan))
    _flags_pages(writer, plan)
    for doc_type in bundle.doc_types():
        writer.canvas.bookmarkPage(_section_key(doc_type))
        writer.canvas.addOutlineEntry(doc_type.value, _section_key(doc_type), level=0)
        for document in bundle.documents_of(doc_type):
            _document_pages(writer, document, storage)
    return writer.bytes()


def _cover(w: _Writer) -> None:
    b = w.bundle
    y = w.heading("Workpaper binder", PAGE_H - 2.5 * MARGIN, 26)
    lines = [
        ("Client", b.client_display_name),
        ("Tax year", str(b.tax_year)),
        ("Firm", b.firm_name),
        ("Generated", b.generated_at.strftime("%Y-%m-%d %H:%M UTC")),
        ("Status", b.label),
        ("Documents", f"{b.documents_verified} of {len(b.documents)} verified"),
        ("Fields", f"{b.fields_verified} of {b.field_count} verified"),
        ("Open flags", f"{b.open_flags} ({b.open_error_flags} errors)"),
    ]
    y -= 10
    for label, value in lines:
        w.text(MARGIN, y, label, 100, BOLD)
        w.text(MARGIN + 110, y, value, PAGE_W - 2 * MARGIN - 110)
        y -= LINE + 3
    # Both lists share the rest of the cover; each gets at least a few lines.
    y = _cover_list(w, y, "Expected documents still missing", b.missing_expected,
                    bottom=MARGIN + 40 + (4 * LINE + 20 if b.rejected else 0))
    if b.rejected:
        _cover_list(w, y, "Rejected documents (not in this binder)", b.rejected,
                    bottom=MARGIN + 40)
    w.end_page()


def _cover_list(w: _Writer, y: float, title: str, labels: list[str], *, bottom: float) -> float:
    y -= 10
    w.text(MARGIN, y, title, 300, BOLD)
    y -= LINE
    rows = labels or ["None"]
    for index, label in enumerate(rows):
        if y < bottom:
            w.text(MARGIN + 10, y, f"... and {len(rows) - index} more", 300)
            y -= LINE
            break
        w.text(MARGIN + 10, y, label, PAGE_W - 2 * MARGIN - 10)
        y -= LINE
    return y


def _toc_pages(w: _Writer, entries: list[_TocEntry]) -> None:
    w.canvas.bookmarkPage("toc")
    w.canvas.addOutlineEntry("Table of contents", "toc", level=0)
    for start in range(0, len(entries), TOC_LINES_PER_PAGE):
        y = w.heading("Table of contents")
        for entry in entries[start : start + TOC_LINES_PER_PAGE]:
            x = MARGIN + 18 * entry.level
            w.text(x, y, entry.title, PAGE_W - MARGIN - x - 50, BOLD if entry.level == 0 else FONT)
            w.canvas.drawRightString(PAGE_W - MARGIN, y, str(entry.page))
            y -= LINE
        w.end_page()


def _flags_pages(w: _Writer, plan: _Plan) -> None:
    flags = w.bundle.flags
    w.canvas.bookmarkPage("flags")
    w.canvas.addOutlineEntry("Flags summary", "flags", level=0)
    for page_index in range(plan.flag_pages):
        y = w.heading("Flags summary")
        if not flags:
            w.text(MARGIN, y, "No flags.", 300)
        rows = flags[page_index * FLAG_ROWS_PER_PAGE : (page_index + 1) * FLAG_ROWS_PER_PAGE]
        for flag in rows:
            state = "resolved" if flag.resolved else "OPEN"
            w.text(MARGIN, y, flag.severity.value.upper(), 50, BOLD)
            w.text(MARGIN + 55, y, state, 60)
            w.text(MARGIN + 120, y, flag.message, PAGE_W - 2 * MARGIN - 120)
            y -= LINE
        w.end_page()


def _document_pages(w: _Writer, document: ExportDocument, storage: Storage) -> None:
    key = f"doc-{document.id}"
    w.canvas.bookmarkPage(key)
    w.canvas.addOutlineEntry(document.title, key, level=1)
    count = len(document.page_image_keys)
    for index, image_key in enumerate(document.page_image_keys, start=1):
        y = w.heading(f"{document.title} - page {index} of {count}", size=12)
        _draw_image(w, image_key, storage, y)
        w.end_page()
    _field_summary(w, document)


def _draw_image(w: _Writer, image_key: str | None, storage: Storage, top: float) -> None:
    data = _load(storage, image_key)
    if data is None:
        w.text(MARGIN, top - 20, "Page image unavailable.", 300)
        return
    image = ImageReader(io.BytesIO(data))
    img_w, img_h = image.getSize()
    box_w, box_h = PAGE_W - 2 * MARGIN, top - 50
    scale = min(box_w / img_w, box_h / img_h)
    draw_w, draw_h = img_w * scale, img_h * scale
    x = MARGIN + (box_w - draw_w) / 2
    w.canvas.drawImage(image, x, top - draw_h, draw_w, draw_h)


def _load(storage: Storage, key: str | None) -> bytes | None:
    if key is None:
        return None
    try:
        return storage.get_bytes(key)
    except StorageError:
        return None


_COLUMNS: list[tuple[str, float, Callable[[ExportField], str]]] = [
    ("Field", 170, lambda f: f.label),
    ("Value", 140, lambda f: _display(f)),
    ("Conf.", 40, lambda f: f"{f.confidence:.2f}"),
    ("Verified by", 120, lambda f: f.verified_by_email or "unverified"),
    ("Corr.", 34, lambda f: "yes" if f.corrected else ""),
]


def _display(field: ExportField) -> str:
    if field.value is None or field.value == "":
        return "(blank)"
    return mask_value(field.value) if should_mask(field.kind, field.value) else field.value


def _field_summary(w: _Writer, document: ExportDocument) -> None:
    pages = _field_pages(document)
    for page_index in range(pages):
        y = w.heading(f"{document.title} - field summary", size=12)
        x = MARGIN
        for title, width, _ in _COLUMNS:
            w.text(x, y, title, width - 4, BOLD)
            x += width
        y -= LINE
        if not document.fields:
            w.text(MARGIN, y, "No fields extracted for this document type.", 400)
        rows = document.fields[
            page_index * FIELD_ROWS_PER_PAGE : (page_index + 1) * FIELD_ROWS_PER_PAGE
        ]
        for field in rows:
            x = MARGIN
            for _, width, getter in _COLUMNS:
                w.text(x, y, getter(field), width - 4)
                x += width
            y -= LINE
        w.end_page()
