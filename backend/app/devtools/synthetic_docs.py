"""Clearly synthetic sample tax forms as PDFs with a real text layer.

Used by the demo seed, the QA end-to-end tests and the pipeline tests. Every page
(except :func:`make_blank_page`) carries a "SAMPLE — NOT A REAL TAX DOCUMENT"
banner, and the defaults use obviously fake names ("SAMPLE EMPLOYER INC") and
sequential placeholder TINs. These are not real forms: the layout is a plain list of
lines, one per schema field, written as ``Box <n> <IRS label>: <value>`` so the
offline :class:`~app.services.llm.FakeLLMClient` classifies and extracts them.

API:
  * ``make_w2(**values)``, ``make_1099_int(...)``, ... : one function per MVP doc type,
    each returning PDF bytes. Keyword arguments override defaults by schema field key;
    ``tax_year=`` sets the printed year.
  * A value of ``None`` prints the box empty (extraction status "blank");
    ``UNREADABLE`` prints an illegible marker (status "unreadable").
  * ``make_1099_b(with_continuation=True)`` produces a two-page statement whose
    second page is a continuation carrying the overall totals.
  * ``make_blank_page()``, ``combine_pdfs(*pdfs)``, ``extract_page_texts(pdf)``.
  * ``MAKERS`` maps each MVP ``DocType`` to its maker; ``make_form(doc_type, ...)``
    dispatches by type.
"""

import io
from collections.abc import Callable, Mapping

from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

from app.models.enums import DocType
from app.schemas.doctypes import DocTypeSchema, FieldSpec, get_schema

BANNER = "SAMPLE \u2014 NOT A REAL TAX DOCUMENT"
UNREADABLE = "[ILLEGIBLE]"
DEFAULT_TAX_YEAR = 2025

_TITLES: dict[DocType, str] = {
    DocType.W2: "Form W-2 Wage and Tax Statement",
    DocType.FORM_1099_INT: "Form 1099-INT Interest Income",
    DocType.FORM_1099_DIV: "Form 1099-DIV Dividends and Distributions",
    DocType.FORM_1099_NEC: "Form 1099-NEC Nonemployee Compensation",
    DocType.FORM_1099_MISC: "Form 1099-MISC Miscellaneous Information",
    DocType.FORM_1099_R: "Form 1099-R Distributions From Pensions, Annuities, Retirement Plans, "
                         "IRAs, etc.",
    DocType.FORM_1099_G: "Form 1099-G Certain Government Payments",
    DocType.FORM_1099_K: "Form 1099-K Payment Card and Third Party Network Transactions",
    DocType.SSA_1099: "Form SSA-1099 Social Security Benefit Statement",
    DocType.FORM_1098: "Form 1098 Mortgage Interest Statement",
    DocType.FORM_1098_T: "Form 1098-T Tuition Statement",
    DocType.FORM_1098_E: "Form 1098-E Student Loan Interest Statement",
    DocType.FORM_1099_B: "Form 1099-B Proceeds From Broker and Barter Exchange Transactions "
                         "(Summary)",
}

_CLIENT_SSN = "123-45-6789"
_MASKED_SSN = "XXX-XX-6789"

_DEFAULTS: dict[DocType, dict[str, str | None]] = {
    DocType.W2: {
        "recipient_tin": _CLIENT_SSN, "payer_tin": "12-3456780",
        "payer_name": "SAMPLE EMPLOYER INC", "control_number": "SAMPLE-0001",
        "recipient_name": "PAT Q SAMPLE", "wages": "52,345.67",
        "federal_withholding": "6,123.45", "ss_wages": "55,000.00", "ss_tax": "3,410.00",
        "medicare_wages": "55,000.00", "medicare_tax": "797.50", "box12a_code": "D",
        "box12a_amount": "2,654.33", "retirement_plan": "X", "state": "CA",
        "state_employer_id": "000-0000-1", "state_wages": "52,345.67", "state_tax": "2,100.00",
    },
    DocType.FORM_1099_INT: {
        "payer_name": "SAMPLE NATIONAL BANK", "payer_tin": "12-3456781",
        "recipient_tin": _MASKED_SSN, "recipient_name": "PAT Q SAMPLE",
        "interest_income": "1,234.56", "us_bond_interest": "100.00",
    },
    DocType.FORM_1099_DIV: {
        "payer_name": "SAMPLE BROKERAGE LLC", "payer_tin": "12-3456782",
        "recipient_tin": _MASKED_SSN, "recipient_name": "PAT Q SAMPLE",
        "ordinary_dividends": "2,500.00", "qualified_dividends": "1,800.00",
        "capital_gain_distributions": "350.00", "foreign_tax_paid": "12.34",
    },
    DocType.FORM_1099_NEC: {
        "payer_name": "SAMPLE CLIENT CO", "payer_tin": "12-3456783",
        "recipient_tin": _MASKED_SSN, "recipient_name": "PAT Q SAMPLE",
        "nonemployee_compensation": "18,000.00",
    },
    DocType.FORM_1099_MISC: {
        "payer_name": "SAMPLE PROPERTY MANAGEMENT", "payer_tin": "12-3456784",
        "recipient_tin": _MASKED_SSN, "recipient_name": "PAT Q SAMPLE",
        "rents": "14,400.00", "other_income": "500.00",
    },
    DocType.FORM_1099_R: {
        "payer_name": "SAMPLE RETIREMENT PLAN", "payer_tin": "12-3456785",
        "recipient_tin": _MASKED_SSN, "recipient_name": "PAT Q SAMPLE",
        "gross_distribution": "10,000.00", "taxable_amount": "10,000.00",
        "federal_withholding": "1,000.00", "distribution_code": "7", "ira_sep_simple": "X",
    },
    DocType.FORM_1099_G: {
        "payer_name": "SAMPLE STATE DEPT OF LABOR", "payer_tin": "12-3456786",
        "recipient_tin": _MASKED_SSN, "recipient_name": "PAT Q SAMPLE",
        "unemployment_compensation": "4,800.00", "state_local_refunds": "312.00",
        "refund_tax_year": "2024", "federal_withholding": "480.00", "state": "CA",
    },
    DocType.FORM_1099_K: {
        "payer_name": "SAMPLE PAYMENTS INC", "payer_tin": "12-3456787",
        "recipient_tin": _MASKED_SSN, "recipient_name": "PAT Q SAMPLE",
        "gross_amount": "25,000.00", "card_not_present": "25,000.00",
        "merchant_category_code": "5734", "payment_transactions": "412",
    },
    DocType.SSA_1099: {
        "recipient_name": "PAT Q SAMPLE", "recipient_tin": _CLIENT_SSN,
        "benefits_paid": "21,600.00", "net_benefits": "21,600.00",
        "federal_withholding": "2,160.00",
    },
    DocType.FORM_1098: {
        "payer_name": "SAMPLE MORTGAGE CO", "payer_tin": "12-3456788",
        "recipient_tin": _CLIENT_SSN, "recipient_name": "PAT Q SAMPLE",
        "mortgage_interest": "9,876.54", "outstanding_principal": "312,000.00",
        "origination_date": "06/15/2020", "property_address": "1 SAMPLE ST, ANYTOWN",
        "number_of_properties": "1",
    },
    DocType.FORM_1098_T: {
        "payer_name": "SAMPLE STATE UNIVERSITY", "payer_tin": "12-3456790",
        "recipient_tin": _MASKED_SSN, "recipient_name": "PAT Q SAMPLE",
        "qualified_tuition": "8,500.00", "scholarships": "2,000.00", "half_time_student": "X",
    },
    DocType.FORM_1098_E: {
        "payer_name": "SAMPLE LOAN SERVICER", "payer_tin": "12-3456791",
        "recipient_tin": _MASKED_SSN, "recipient_name": "PAT Q SAMPLE",
        "student_loan_interest": "1,450.00",
    },
    DocType.FORM_1099_B: {
        "payer_name": "SAMPLE BROKERAGE LLC", "payer_tin": "12-3456782",
        "recipient_tin": _MASKED_SSN, "recipient_name": "PAT Q SAMPLE",
        "account_number": "SAMPLE-123", "short_term_proceeds": "12,000.00",
        "short_term_cost_basis": "11,000.00", "short_term_gain_loss": "1,000.00",
        "long_term_proceeds": "30,000.00", "long_term_cost_basis": "24,000.00",
        "long_term_gain_loss": "6,000.00", "total_proceeds": "42,000.00",
        "total_cost_basis": "35,000.00",
    },
}

# On the two-page 1099-B these overall totals move to the continuation page.
_B_CONTINUATION_KEYS = ("total_proceeds", "total_cost_basis", "federal_withholding",
                        "aggregate_1256_gain_loss")

_MARGIN = 54
_LINE = 15


def default_values(doc_type: DocType) -> dict[str, str | None]:
    """Every schema key of the type with its default printed value (None = blank)."""
    schema = _schema(doc_type)
    defaults = _DEFAULTS[doc_type]
    return {spec.key: defaults.get(spec.key) for spec in schema.fields}


def _schema(doc_type: DocType) -> DocTypeSchema:
    schema = get_schema(doc_type)
    if schema is None or doc_type not in _DEFAULTS:
        raise ValueError(f"no synthetic generator for {doc_type}")
    return schema


def _line(spec: FieldSpec, value: str | None) -> str:
    prefix = f"Box {spec.box} " if spec.box else ""
    return f"{prefix}{spec.label}: {value or ''}".rstrip()


def _draw_page(pdf: canvas.Canvas, heading: list[str], lines: list[str]) -> None:
    width, height = LETTER
    pdf.setFont("Helvetica-Bold", 13)
    pdf.setFillColorRGB(0.75, 0, 0)
    pdf.drawString(_MARGIN, height - _MARGIN, BANNER)
    pdf.setFillColorRGB(0, 0, 0)
    y = height - _MARGIN - 2 * _LINE
    pdf.setFont("Helvetica-Bold", 10)
    for text in heading:
        pdf.drawString(_MARGIN, y, text)
        y -= _LINE
    pdf.setFont("Helvetica", 9)
    y -= _LINE / 2
    for text in lines:
        pdf.drawString(_MARGIN, y, text)
        y -= _LINE
    pdf.setFont("Helvetica-Oblique", 8)
    pdf.drawString(_MARGIN, _MARGIN / 2, BANNER)
    pdf.showPage()


def _resolve(doc_type: DocType, values: Mapping[str, str | None]) -> dict[str, str | None]:
    resolved = default_values(doc_type)
    unknown = set(values) - set(resolved)
    if unknown:
        raise ValueError(f"unknown field keys for {doc_type}: {sorted(unknown)}")
    resolved.update(values)
    return resolved


def _render(pages: list[tuple[list[str], list[str]]]) -> bytes:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=LETTER, invariant=True)
    pdf.setTitle(BANNER)
    for heading, lines in pages:
        _draw_page(pdf, heading, lines)
    pdf.save()
    return buffer.getvalue()


def make_form(doc_type: DocType, *, tax_year: int = DEFAULT_TAX_YEAR,
              **values: str | None) -> bytes:
    """One-page synthetic form for any MVP doc type (1099-B: see make_1099_b)."""
    if doc_type == DocType.FORM_1099_B:
        return _render_1099_b(tax_year, True, values)
    schema = _schema(doc_type)
    resolved = _resolve(doc_type, values)
    heading = [_TITLES[doc_type], f"Tax Year: {tax_year}"]
    return _render([(heading, [_line(s, resolved[s.key]) for s in schema.fields])])


def make_1099_b(*, tax_year: int = DEFAULT_TAX_YEAR, with_continuation: bool = True,
                **values: str | None) -> bytes:
    """1099-B summary; with_continuation puts the overall totals on a second page
    that classifies as a continuation of the first."""
    return _render_1099_b(tax_year, with_continuation, values)


def _render_1099_b(tax_year: int, with_continuation: bool,
                   values: Mapping[str, str | None]) -> bytes:
    schema = _schema(DocType.FORM_1099_B)
    resolved = _resolve(DocType.FORM_1099_B, values)
    heading = [_TITLES[DocType.FORM_1099_B], f"Tax Year: {tax_year}"]
    if not with_continuation:
        return _render([(heading, [_line(s, resolved[s.key]) for s in schema.fields])])
    first = [_line(s, resolved[s.key]) for s in schema.fields
             if s.key not in _B_CONTINUATION_KEYS]
    second = [
        "Lot detail is summarized; see the brokerage statement for each sale.",
        *(_line(s, resolved[s.key]) for s in schema.fields if s.key in _B_CONTINUATION_KEYS),
    ]
    continuation_heading = ["Form 1099-B (continued)", "Continuation page 2 of 2"]
    return _render([(heading, first), (continuation_heading, second)])


def make_blank_page() -> bytes:
    """A truly empty page (no banner, no text): classifies as BLANK."""
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=LETTER, invariant=True)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def combine_pdfs(*pdfs: bytes) -> bytes:
    """Concatenate PDFs into one multi-document upload."""
    writer = PdfWriter()
    for data in pdfs:
        for page in PdfReader(io.BytesIO(data)).pages:
            writer.add_page(page)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def extract_page_texts(pdf: bytes) -> list[str]:
    """Text layer per page (pypdf), handy for tests that skip ingest."""
    return [page.extract_text() or "" for page in PdfReader(io.BytesIO(pdf)).pages]


def _maker(doc_type: DocType) -> Callable[..., bytes]:
    def make(*, tax_year: int = DEFAULT_TAX_YEAR, **values: str | None) -> bytes:
        return make_form(doc_type, tax_year=tax_year, **values)

    make.__name__ = f"make_{doc_type.value.lower().replace('-', '_')}"
    make.__doc__ = f"Synthetic {_TITLES[doc_type].split(' ', 2)[1]} as PDF bytes."
    return make


make_w2 = _maker(DocType.W2)
make_1099_int = _maker(DocType.FORM_1099_INT)
make_1099_div = _maker(DocType.FORM_1099_DIV)
make_1099_nec = _maker(DocType.FORM_1099_NEC)
make_1099_misc = _maker(DocType.FORM_1099_MISC)
make_1099_r = _maker(DocType.FORM_1099_R)
make_1099_g = _maker(DocType.FORM_1099_G)
make_1099_k = _maker(DocType.FORM_1099_K)
make_ssa_1099 = _maker(DocType.SSA_1099)
make_1098 = _maker(DocType.FORM_1098)
make_1098_t = _maker(DocType.FORM_1098_T)
make_1098_e = _maker(DocType.FORM_1098_E)

MAKERS: dict[DocType, Callable[..., bytes]] = {
    DocType.W2: make_w2,
    DocType.FORM_1099_INT: make_1099_int,
    DocType.FORM_1099_DIV: make_1099_div,
    DocType.FORM_1099_NEC: make_1099_nec,
    DocType.FORM_1099_MISC: make_1099_misc,
    DocType.FORM_1099_R: make_1099_r,
    DocType.FORM_1099_G: make_1099_g,
    DocType.FORM_1099_K: make_1099_k,
    DocType.SSA_1099: make_ssa_1099,
    DocType.FORM_1098: make_1098,
    DocType.FORM_1098_T: make_1098_t,
    DocType.FORM_1098_E: make_1098_e,
    DocType.FORM_1099_B: make_1099_b,
}
