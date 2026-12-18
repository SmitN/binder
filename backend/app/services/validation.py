"""Deterministic validation rules. Pure Python: no DB, no LLM, no I/O.

Inputs are plain facts (built by app/jobs/validate.py from rows); outputs are
:class:`FlagSpec` values. Flag messages name boxes and doc types but never field
values (those are PII), so a message is safe to show anywhere and to log.

Severity per rule key (product decision):
  error: tax_year_mismatch, invalid_tin, div_qualified_gt_ordinary, required_missing,
         r_taxable_gt_gross
  warn:  w2_ss_tax_ratio, w2_medicare_tax_ratio, w2_withholding_gt_wages,
         duplicate_document, expected_missing, low_quality_page, negative_amount,
         invalid_format
  info:  classified_other
"""

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal

from app.models.enums import DocType, ExpectedDocumentStatus, FlagSeverity
from app.schemas.doctypes import TIN_KINDS, DocTypeSchema, FieldSpec, get_schema
from app.services.normalize import parse_money

LOW_CONFIDENCE_THRESHOLD = 0.7
CONFIDENCE_CAP = 0.5
LOW_QUALITY_THRESHOLD = 0.4

# Social Security contribution and benefit base by tax year (SSA). Years not listed
# skip the wage-base-dependent rule rather than assume a figure. 2026 is left out
# until it is confirmed against SSA's published table.
SS_WAGE_BASE: dict[int, Decimal] = {
    2023: Decimal("160200"),
    2024: Decimal("168600"),
    2025: Decimal("176100"),
}
SS_RATE = Decimal("0.062")
MEDICARE_RATE = Decimal("0.0145")
ADDITIONAL_MEDICARE_RATE = Decimal("0.009")
ADDITIONAL_MEDICARE_THRESHOLD = Decimal("200000")

_ERROR = FlagSeverity.ERROR
_WARN = FlagSeverity.WARN
_INFO = FlagSeverity.INFO


@dataclass(frozen=True)
class FlagSpec:
    rule_key: str
    severity: FlagSeverity
    message: str
    related_field_ids: tuple[str, ...] = ()
    # Field-level rule failures cap the related fields' confidence at CONFIDENCE_CAP.
    caps_confidence: bool = False
    # The one document the flag is about (None for engagement-wide rules such as
    # duplicates or expected documents). Not part of the upsert identity.
    document_id: str | None = None

    def key(self) -> tuple[str, tuple[str, ...], str]:
        """Upsert identity: (rule_key, related_field_ids). Flags with no related
        field (document- or engagement-level) add the message, which carries the
        document reference, so distinct issues don't collapse into one flag."""
        ids = tuple(sorted(self.related_field_ids))
        return (self.rule_key, ids, "" if ids else self.message)


@dataclass(frozen=True)
class FieldFacts:
    id: str
    key: str
    raw: str  # effective raw: corrected value if any, else as extracted ("" = unreadable)
    normalized: str | None


@dataclass(frozen=True)
class DocumentFacts:
    id: str
    doc_type: DocType
    tax_year: int | None
    fields: Mapping[str, FieldFacts] = field(default_factory=dict)

    @property
    def ref(self) -> str:
        """Short, non-PII handle used in messages to tell documents apart."""
        return f"{_type_label(self.doc_type)} {self.id[:8]}"


@dataclass(frozen=True)
class PageFacts:
    id: str
    doc_type: DocType | None
    quality_score: float | None


@dataclass(frozen=True)
class ExpectedFacts:
    id: str
    doc_type: DocType
    payer_name: str | None
    status: ExpectedDocumentStatus
    source: str


@dataclass(frozen=True)
class EngagementResult:
    flags: list[FlagSpec]
    # Expected documents that a received document now satisfies.
    received_expected_ids: frozenset[str]


def _type_label(doc_type: DocType) -> str:
    return "W-2" if doc_type == DocType.W2 else doc_type.value


def _box(spec: FieldSpec) -> str:
    return f"Box {spec.box} ({spec.label})" if spec.box else spec.label


def _amount(doc: DocumentFacts, key: str) -> Decimal | None:
    facts = doc.fields.get(key)
    return None if facts is None else parse_money(facts.normalized)


def _ids(doc: DocumentFacts, *keys: str) -> tuple[str, ...]:
    return tuple(doc.fields[k].id for k in keys if k in doc.fields)


def _close(actual: Decimal, expected: Decimal) -> bool:
    # Per-paycheck rounding drifts by cents; allow $1 or 0.5%, whichever is larger.
    tolerance = max(Decimal("1.00"), abs(expected) * Decimal("0.005"))
    return abs(actual - expected) <= tolerance


# --- TIN sanity (structure only; there is no public checksum) ----------------------

_INVALID_EIN_PREFIXES = frozenset(
    {"00", "07", "08", "09", "17", "18", "19", "28", "29", "49", "69", "70", "78", "79", "89",
     "96", "97"}
)


def _ssn_plausible(ssn: str) -> bool:
    area, group, serial = ssn.split("-")
    return area not in {"000", "666"} and group != "00" and serial != "0000"


def tin_is_valid(kind: str, normalized: str | None) -> bool:
    if normalized is None:
        return False
    if normalized.startswith("X"):
        return True  # truncated on the form; nothing left to check
    if re.fullmatch(r"\d{3}-\d{2}-\d{4}", normalized):
        if kind == "ein":
            return False
        # Area 9xx is never an SSN but is the ITIN range, which is a valid TIN.
        return _ssn_plausible(normalized) and (kind == "tin" or normalized[0] != "9")
    if re.fullmatch(r"\d{2}-\d{7}", normalized):
        return kind != "ssn" and normalized[:2] not in _INVALID_EIN_PREFIXES
    if re.fullmatch(r"\d{9}", normalized):
        return kind == "tin" and len(set(normalized)) > 1
    return False


# --- document rules ----------------------------------------------------------------


def _field_rules(doc: DocumentFacts, schema: DocTypeSchema) -> list[FlagSpec]:
    title = schema.title
    flags: list[FlagSpec] = []
    for spec in schema.fields:
        facts = doc.fields.get(spec.key)
        if facts is None:
            if spec.required:
                flags.append(FlagSpec("required_missing", _ERROR,
                                      f"{title} {_box(spec)} is blank on {doc.ref}."))
            continue
        if not facts.raw.strip():
            if spec.required:
                flags.append(FlagSpec("required_missing", _ERROR,
                                      f"{title} {_box(spec)} is unreadable.", (facts.id,), True))
            continue
        flags.extend(_format_rules(title, spec, facts))
    return flags


def _format_rules(title: str, spec: FieldSpec, facts: FieldFacts) -> list[FlagSpec]:
    ids = (facts.id,)
    if spec.kind in TIN_KINDS:
        if not tin_is_valid(spec.kind, facts.normalized):
            what = {"ssn": "an SSN", "ein": "an EIN"}.get(spec.kind, "a TIN")
            return [FlagSpec("invalid_tin", _ERROR,
                             f"{title} {_box(spec)} is not a valid {what}.", ids, True)]
        return []
    if spec.kind != "text" and facts.normalized is None:
        return [FlagSpec("invalid_format", _WARN,
                         f"{title} {_box(spec)} is not in a recognizable {spec.kind} format.",
                         ids, True)]
    if spec.kind == "money" and not spec.allow_negative:
        value = parse_money(facts.normalized)
        if value is not None and value < 0:
            return [FlagSpec("negative_amount", _WARN,
                             f"{title} {_box(spec)} is negative.", ids, True)]
    return []


def _w2_rules(doc: DocumentFacts, tax_year: int | None) -> list[FlagSpec]:
    flags: list[FlagSpec] = []
    wages, withheld = _amount(doc, "wages"), _amount(doc, "federal_withholding")
    if wages is not None and withheld is not None and withheld > wages:
        flags.append(FlagSpec("w2_withholding_gt_wages", _WARN,
                              "W-2 Box 2 (federal income tax withheld) is greater than Box 1 "
                              "(wages).", _ids(doc, "wages", "federal_withholding"), True))
    flags.extend(_w2_ss_rule(doc, tax_year))
    flags.extend(_w2_medicare_rule(doc))
    return flags


def _w2_ss_rule(doc: DocumentFacts, tax_year: int | None) -> list[FlagSpec]:
    ss_wages, ss_tax = _amount(doc, "ss_wages"), _amount(doc, "ss_tax")
    base = SS_WAGE_BASE.get(tax_year) if tax_year is not None else None
    if ss_wages is None or ss_tax is None or base is None:
        return []
    subject = ss_wages + (_amount(doc, "ss_tips") or Decimal(0))
    ids = _ids(doc, "ss_wages", "ss_tax", "ss_tips")
    if not _close(ss_tax, SS_RATE * min(subject, base)):
        return [FlagSpec("w2_ss_tax_ratio", _WARN,
                         "W-2 Box 4 is not 6.2% of Box 3 + Box 7 (capped at the "
                         f"{tax_year} Social Security wage base).", ids, True)]
    if subject > base + 1:
        return [FlagSpec("w2_ss_tax_ratio", _WARN,
                         f"W-2 Box 3 + Box 7 exceed the {tax_year} Social Security wage base.",
                         ids, True)]
    return []


def _w2_medicare_rule(doc: DocumentFacts) -> list[FlagSpec]:
    wages, tax = _amount(doc, "medicare_wages"), _amount(doc, "medicare_tax")
    if wages is None or tax is None:
        return []
    expected = MEDICARE_RATE * wages + ADDITIONAL_MEDICARE_RATE * max(
        Decimal(0), wages - ADDITIONAL_MEDICARE_THRESHOLD
    )
    if _close(tax, expected):
        return []
    return [FlagSpec("w2_medicare_tax_ratio", _WARN,
                     "W-2 Box 6 is not 1.45% of Box 5 (plus 0.9% Additional Medicare Tax "
                     "over $200,000).", _ids(doc, "medicare_wages", "medicare_tax"), True)]


def _greater_than_rule(doc: DocumentFacts, rule_key: str, smaller_key: str, larger_key: str,
                       message: str) -> list[FlagSpec]:
    part, whole = _amount(doc, smaller_key), _amount(doc, larger_key)
    if part is None or whole is None or part <= whole:
        return []
    return [FlagSpec(rule_key, _ERROR, message, _ids(doc, smaller_key, larger_key), True)]


def validate_document(doc: DocumentFacts, tax_year: int | None) -> list[FlagSpec]:
    """Rules that look at one document. ``tax_year`` picks the wage base (the
    document's detected year, else the engagement's)."""
    if doc.doc_type == DocType.OTHER:
        return [FlagSpec("classified_other", _INFO,
                         f"Pages of {doc.ref} did not match a known form type; review and "
                         "reclassify if needed.")]
    schema = get_schema(doc.doc_type)
    if schema is None:
        return []
    flags = _field_rules(doc, schema)
    if doc.doc_type == DocType.W2:
        flags.extend(_w2_rules(doc, tax_year))
    elif doc.doc_type == DocType.FORM_1099_R:
        flags.extend(_greater_than_rule(
            doc, "r_taxable_gt_gross", "taxable_amount", "gross_distribution",
            "1099-R Box 2a (taxable amount) is greater than Box 1 (gross distribution)."))
    elif doc.doc_type == DocType.FORM_1099_DIV:
        flags.extend(_greater_than_rule(
            doc, "div_qualified_gt_ordinary", "qualified_dividends", "ordinary_dividends",
            "1099-DIV Box 1b (qualified dividends) is greater than Box 1a (total ordinary "
            "dividends)."))
    return flags


# --- engagement rules --------------------------------------------------------------


def _tax_year_rule(docs: Sequence[DocumentFacts], engagement_year: int) -> list[FlagSpec]:
    return [
        FlagSpec("tax_year_mismatch", _ERROR,
                 f"{doc.ref} is for tax year {doc.tax_year}, not the engagement year "
                 f"{engagement_year}.", document_id=doc.id)
        for doc in docs
        if doc.tax_year is not None and doc.tax_year != engagement_year
    ]


def _identity_key(doc: DocumentFacts) -> tuple[object, ...] | None:
    schema = get_schema(doc.doc_type)
    if schema is None:
        return None
    tin_key = "payer_tin" if schema.has("payer_tin") else "recipient_tin"
    tin = doc.fields.get(tin_key)
    amounts = tuple(sorted(
        (f.key, doc.fields[f.key].normalized) for f in schema.fields
        if f.kind == "money" and f.key in doc.fields and doc.fields[f.key].normalized
    ))
    if tin is None or not tin.normalized or not amounts:
        return None
    return (doc.doc_type, tin.normalized, amounts)


def _duplicate_rule(docs: Sequence[DocumentFacts]) -> list[FlagSpec]:
    groups: dict[tuple[object, ...], list[DocumentFacts]] = defaultdict(list)
    for doc in docs:
        identity = _identity_key(doc)
        if identity is not None:
            groups[identity].append(doc)
    flags = []
    for group in groups.values():
        if len(group) < 2:
            continue
        ids = tuple(f.id for doc in group for f in doc.fields.values())
        flags.append(FlagSpec("duplicate_document", _WARN,
                              f"{len(group)} {_type_label(group[0].doc_type)} documents have the "
                              "same payer TIN and amounts; one may be a duplicate.", ids))
    return flags


def _name_key(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def _names_match(expected: str | None, actual: str | None) -> bool:
    want, have = _name_key(expected), _name_key(actual)
    return not want or (bool(have) and (want in have or have in want))


def match_expected(
    expected: Sequence[ExpectedFacts], docs: Sequence[DocumentFacts],
    payer_names: Mapping[str, str | None],
) -> frozenset[str]:
    """Ids of expected documents satisfied by a received document. Each document
    satisfies at most one expectation; named expectations are matched first."""
    available = list(docs)
    matched: set[str] = set()
    ordered = sorted(
        (e for e in expected if e.status != ExpectedDocumentStatus.WAIVED),
        key=lambda e: (not _name_key(e.payer_name), e.id),
    )
    for exp in ordered:
        for doc in available:
            if doc.doc_type == exp.doc_type and _names_match(exp.payer_name,
                                                             payer_names.get(doc.id)):
                matched.add(exp.id)
                available.remove(doc)
                break
    return frozenset(matched)


def _expected_rule(expected: Sequence[ExpectedFacts], matched: frozenset[str]) -> list[FlagSpec]:
    missing: dict[tuple[DocType, str], int] = defaultdict(int)
    for exp in expected:
        if exp.status != ExpectedDocumentStatus.WAIVED and exp.id not in matched:
            missing[(exp.doc_type, exp.source)] += 1
    flags = []
    for (doc_type, source), count in sorted(missing.items()):
        origin = "from the prior year" if source == "prior_year" else "added manually"
        noun = "document has" if count == 1 else "documents have"
        flags.append(FlagSpec("expected_missing", _WARN,
                              f"{count} expected {_type_label(doc_type)} {noun} not been received "
                              f"({origin})."))
    return flags


def _quality_rule(pages: Iterable[PageFacts]) -> list[FlagSpec]:
    low = [p for p in pages if p.doc_type != DocType.BLANK and p.quality_score is not None
           and p.quality_score < LOW_QUALITY_THRESHOLD]
    if not low:
        return []
    noun = "page has" if len(low) == 1 else "pages have"
    return [FlagSpec("low_quality_page", _WARN,
                     f"{len(low)} {noun} low image quality; check the values or ask for a "
                     "re-scan.")]


def validate_engagement(
    engagement_year: int,
    docs: Sequence[DocumentFacts],
    pages: Sequence[PageFacts],
    expected: Sequence[ExpectedFacts],
    payer_names: Mapping[str, str | None],
) -> EngagementResult:
    """All rules for an engagement: each document's rules plus cross-document ones.
    ``docs`` excludes rejected documents."""
    flags: list[FlagSpec] = []
    for doc in docs:
        flags.extend(
            replace(spec, document_id=doc.id)
            for spec in validate_document(doc, doc.tax_year or engagement_year)
        )
    flags.extend(_tax_year_rule(docs, engagement_year))
    flags.extend(_duplicate_rule(docs))
    matched = match_expected(expected, docs, payer_names)
    flags.extend(_expected_rule(expected, matched))
    flags.extend(_quality_rule(pages))
    return EngagementResult(_dedupe(flags), matched)


def _dedupe(flags: Iterable[FlagSpec]) -> list[FlagSpec]:
    seen: dict[tuple[str, tuple[str, ...], str], FlagSpec] = {}
    for flag in flags:
        seen.setdefault(flag.key(), flag)
    return list(seen.values())
