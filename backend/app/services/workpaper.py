"""Workpaper XLSX: Summary, one sheet per doc type (row per document, column per
schema field), Flags and Verification. Amounts stay Decimal until the cell, where
openpyxl needs a float to store a real number."""

import io
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app.models.enums import DocType
from app.services.export_bundle import ColumnSpec, ExportBundle, ExportDocument, ExportField
from app.services.review import mask_value, parse_decimal, should_mask

CURRENCY_FORMAT = "#,##0.00;[Red]-#,##0.00"
PERCENT_FORMAT = "0.00"
DATETIME_FORMAT = "yyyy-mm-dd hh:mm"
_NUMERIC_KINDS = {"money", "percent"}
_BOLD = Font(bold=True)
_UNVERIFIED_FILL = PatternFill("solid", fgColor="FFF2CC")


def _append(sheet: Worksheet, row: Sequence[Any]) -> None:
    """Every row goes through here. openpyxl stores any string starting with "=" as a
    formula; client names, payer names and values come from documents (and the
    model), so one could otherwise exfiltrate other cells when the CPA opens the
    file. Force every string cell to be literal text."""
    sheet.append(list(row))
    for cell in sheet[sheet.max_row]:
        if isinstance(cell.value, str):
            cell.data_type = "s"


def build_workpaper(bundle: ExportBundle) -> bytes:
    workbook = Workbook()
    _summary(workbook.worksheets[0], bundle)
    for doc_type in bundle.doc_types():
        _doc_type_sheet(workbook.create_sheet(doc_type.value), bundle, doc_type)
    _flags(workbook.create_sheet("Flags"), bundle)
    _verification(workbook.create_sheet("Verification"), bundle)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _header(sheet: Worksheet, titles: Sequence[str], widths: Sequence[float]) -> None:
    _append(sheet, list(titles))
    for cell in sheet[1]:
        cell.font = _BOLD
    sheet.freeze_panes = "A2"
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width


def _naive_utc(value: datetime | None) -> datetime | None:
    # Excel has no timezone support; every timestamp here is UTC (column says so).
    return value.replace(tzinfo=None) if value is not None else None


def _summary(sheet: Worksheet, bundle: ExportBundle) -> None:
    sheet.title = "Summary"
    # The status is in the very first cell, so nobody mistakes a draft for final.
    _header(sheet, [f"Workpaper ({bundle.label})", "Value"], [28, 48])
    rows: list[tuple[str, Any]] = [
        ("Client", bundle.client_display_name),
        ("Tax year", bundle.tax_year),
        ("Firm", bundle.firm_name),
        ("Engagement status", bundle.engagement_status),
        ("Export status", bundle.label),
        ("Generated (UTC)", _naive_utc(bundle.generated_at)),
        ("Documents", len(bundle.documents)),
        ("Documents verified", bundle.documents_verified),
        ("Documents rejected", bundle.rejected_count),
        ("Fields", bundle.field_count),
        ("Fields verified", bundle.fields_verified),
        ("Open flags", bundle.open_flags),
        ("Open error flags", bundle.open_error_flags),
        ("Expected documents missing", len(bundle.missing_expected)),
        ("Shaded values", "AI draft, not yet verified by a person"),
    ]
    for label, value in rows:
        _append(sheet, [label, value])
    sheet["B7"].number_format = DATETIME_FORMAT


def _doc_type_sheet(sheet: Worksheet, bundle: ExportBundle, doc_type: DocType) -> None:
    columns = bundle.columns.get(doc_type, [])
    fixed = ["Document ID", "Payer", "Tax year", "Status"]
    _header(
        sheet,
        fixed + [c.title for c in columns],
        [38, 28, 10, 12] + [max(14.0, min(40.0, len(c.title) + 2)) for c in columns],
    )
    for row_index, document in enumerate(bundle.documents_of(doc_type), start=2):
        by_key = {f.key: f for f in document.fields}
        _append(sheet, _fixed_cells(document) + [_cell(by_key.get(c.key), c) for c in columns])
        for col_index, column in enumerate(columns, start=len(fixed) + 1):
            cell = sheet.cell(row=row_index, column=col_index)
            source = by_key.get(column.key)
            if source is not None and source.verified_at is None:
                cell.fill = _UNVERIFIED_FILL  # an AI draft no human has checked
            if isinstance(cell.value, float):
                cell.number_format = PERCENT_FORMAT if column.kind == "percent" else CURRENCY_FORMAT


def _fixed_cells(document: ExportDocument) -> list[Any]:
    return [
        str(document.id),
        document.payer_name or "",
        document.tax_year_detected,
        document.status.value,
    ]


def _cell(field: ExportField | None, column: ColumnSpec) -> Any:
    if field is None or field.value is None or field.value == "":
        return None
    if should_mask(column.kind, field.value):
        return mask_value(field.value)
    if column.kind in _NUMERIC_KINDS:
        number = parse_decimal(field.value)
        return float(number) if number is not None else field.value
    if column.kind == "year" and field.value.strip().isdigit():
        return int(field.value.strip())
    return field.value


def _flags(sheet: Worksheet, bundle: ExportBundle) -> None:
    _header(
        sheet,
        ["Severity", "Rule", "Message", "Status", "Resolution note", "Related fields"],
        [10, 26, 60, 10, 40, 40],
    )
    for flag in bundle.flags:
        _append(
            sheet,
            [
                flag.severity.value,
                flag.rule_key,
                flag.message,
                "resolved" if flag.resolved else "open",
                flag.resolution_note or "",
                ", ".join(flag.related_field_ids),
            ],
        )


def _verification(sheet: Worksheet, bundle: ExportBundle) -> None:
    _header(
        sheet,
        [
            "Doc type",
            "Payer",
            "Document ID",
            "Field",
            "Verified by",
            "Verified at (UTC)",
            "Corrected",
        ],
        [14, 28, 38, 32, 32, 20, 10],
    )
    for document in bundle.documents:
        for field in document.fields:
            _append(
                sheet,
                [
                    document.doc_type.value,
                    document.payer_name or "",
                    str(document.id),
                    field.label,
                    (field.verified_by_email or "") if field.verified_at else "unverified",
                    _naive_utc(field.verified_at),
                    "yes" if field.corrected else "no",
                ],
            )
            sheet.cell(row=sheet.max_row, column=6).number_format = DATETIME_FORMAT
