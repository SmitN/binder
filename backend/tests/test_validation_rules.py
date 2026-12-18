import uuid

import pytest
from app.models.enums import DocType, ExpectedDocumentStatus, FlagSeverity
from app.schemas.doctypes import get_schema
from app.services.normalize import normalize
from app.services.validation import (
    LOW_CONFIDENCE_THRESHOLD,
    SS_WAGE_BASE,
    DocumentFacts,
    ExpectedFacts,
    FieldFacts,
    PageFacts,
    tin_is_valid,
    validate_document,
    validate_engagement,
)

W2_OK = {
    "recipient_tin": "123-45-6789", "payer_tin": "12-3456780", "payer_name": "SAMPLE EMPLOYER",
    "wages": "50,000.00", "federal_withholding": "5,000.00", "ss_wages": "50,000.00",
    "ss_tax": "3,100.00", "medicare_wages": "50,000.00", "medicare_tax": "725.00",
}


def make_doc(doc_type, values, *, tax_year=2025, doc_id=None):
    schema = get_schema(doc_type)
    fields = {}
    for key, raw in values.items():
        kind = schema.get(key).kind if schema else "text"
        fields[key] = FieldFacts(f"{key}-{doc_id or 'x'}", key, raw,
                                 normalize(kind, raw) if raw else None)
    return DocumentFacts(doc_id or str(uuid.uuid4()), doc_type, tax_year, fields)


def keys(flags):
    return sorted(f.rule_key for f in flags)


def by_rule(flags, rule):
    return [f for f in flags if f.rule_key == rule]


def test_constants():
    assert LOW_CONFIDENCE_THRESHOLD == 0.7
    assert 2026 not in SS_WAGE_BASE  # not confirmed against SSA; rule skips that year


def test_clean_w2_has_no_flags():
    assert validate_document(make_doc(DocType.W2, W2_OK), 2025) == []


# --- required_missing ----------------------------------------------------------------


def test_required_blank_field_flags_without_field_id():
    values = {k: v for k, v in W2_OK.items() if k != "wages"}
    flags = validate_document(make_doc(DocType.W2, values), 2025)
    [flag] = by_rule(flags, "required_missing")
    assert flag.severity == FlagSeverity.ERROR
    assert flag.related_field_ids == ()
    assert "Box 1" in flag.message and "blank" in flag.message


def test_required_unreadable_field_flags_with_field_id_and_caps():
    flags = validate_document(make_doc(DocType.W2, {**W2_OK, "wages": ""}, doc_id="d"), 2025)
    [flag] = by_rule(flags, "required_missing")
    assert flag.related_field_ids == ("wages-d",)
    assert flag.caps_confidence
    assert "unreadable" in flag.message


def test_optional_blank_field_is_fine():
    values = {k: v for k, v in W2_OK.items() if k != "ss_tips"}
    assert by_rule(validate_document(make_doc(DocType.W2, values), 2025),
                   "required_missing") == []


# --- invalid_tin -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "value", "ok"),
    [
        ("ssn", "123-45-6789", True),
        ("ssn", "XXX-XX-6789", True),
        ("ssn", "000-12-3456", False),
        ("ssn", "666-12-3456", False),
        ("ssn", "123-00-4567", False),
        ("ssn", "123-45-0000", False),
        ("ssn", "912-70-1234", False),  # ITIN range is not an SSN
        ("tin", "912-70-1234", True),
        ("ssn", "12-3456789", False),
        ("ein", "12-3456789", True),
        ("ein", "00-0000001", False),
        ("ein", "07-1234567", False),
        ("ein", "123-45-6789", False),
        ("tin", "123456789", True),
        ("tin", "111111111", False),
        ("tin", None, False),
    ],
)
def test_tin_is_valid(kind, value, ok):
    assert tin_is_valid(kind, value) is ok


def test_invalid_tin_flag_pass_and_fail():
    bad = validate_document(make_doc(DocType.W2, {**W2_OK, "payer_tin": "00-0000001"}), 2025)
    [flag] = by_rule(bad, "invalid_tin")
    assert flag.severity == FlagSeverity.ERROR and flag.caps_confidence
    unparseable = validate_document(make_doc(DocType.W2, {**W2_OK, "recipient_tin": "12345"}),
                                    2025)
    assert by_rule(unparseable, "invalid_tin")
    assert by_rule(validate_document(make_doc(DocType.W2, W2_OK), 2025), "invalid_tin") == []


def test_invalid_format_for_dates_and_money():
    doc = make_doc(DocType.FORM_1098, {
        "payer_name": "L", "payer_tin": "12-3456789", "recipient_tin": "123-45-6789",
        "mortgage_interest": "lots", "origination_date": "13/45/2020",
    })
    flags = by_rule(validate_document(doc, 2025), "invalid_format")
    assert len(flags) == 2 and all(f.severity == FlagSeverity.WARN for f in flags)


# --- negative_amount ---------------------------------------------------------------


def test_negative_amount_flags_unless_allowed():
    neg = validate_document(make_doc(DocType.W2, {**W2_OK, "state_tax": "(10.00)"}), 2025)
    [flag] = by_rule(neg, "negative_amount")
    assert flag.severity == FlagSeverity.WARN
    b = make_doc(DocType.FORM_1099_B, {
        "payer_name": "B", "payer_tin": "12-3456789", "recipient_tin": "XXX-XX-1234",
        "total_proceeds": "100.00", "short_term_gain_loss": "(50.00)",
    })
    assert by_rule(validate_document(b, 2025), "negative_amount") == []


# --- W-2 arithmetic ----------------------------------------------------------------


def test_ss_tax_ratio_fail_and_tolerance():
    off = validate_document(make_doc(DocType.W2, {**W2_OK, "ss_tax": "2,000.00"}), 2025)
    [flag] = by_rule(off, "w2_ss_tax_ratio")
    assert flag.severity == FlagSeverity.WARN and flag.caps_confidence
    assert "2,000" not in flag.message and "3,100" not in flag.message
    near = validate_document(make_doc(DocType.W2, {**W2_OK, "ss_tax": "3,100.90"}), 2025)
    assert by_rule(near, "w2_ss_tax_ratio") == []


def test_ss_tax_includes_tips():
    values = {**W2_OK, "ss_tips": "1,000.00", "ss_tax": "3,162.00"}
    assert by_rule(validate_document(make_doc(DocType.W2, values), 2025), "w2_ss_tax_ratio") == []


def test_ss_tax_capped_at_wage_base():
    capped = "10,918.20"  # 6.2% of the 2025 base, 176,100
    values = {**W2_OK, "wages": "250,000.00", "ss_wages": "176,100.00", "ss_tax": capped,
              "medicare_wages": "250,000.00", "medicare_tax": "4,075.00"}
    assert validate_document(make_doc(DocType.W2, values), 2025) == []
    over = {**values, "ss_wages": "250,000.00", "ss_tax": capped}
    [flag] = by_rule(validate_document(make_doc(DocType.W2, over), 2025), "w2_ss_tax_ratio")
    assert "wage base" in flag.message


def test_ss_rule_skipped_for_unknown_year():
    values = {**W2_OK, "ss_tax": "1.00"}
    assert by_rule(validate_document(make_doc(DocType.W2, values), 2026), "w2_ss_tax_ratio") == []
    assert by_rule(validate_document(make_doc(DocType.W2, values), None),
                   "w2_ss_tax_ratio") == []


def test_medicare_ratio_with_additional_tax():
    # 250,000 * 1.45% + 50,000 * 0.9% = 3,625 + 450
    values = {**W2_OK, "medicare_wages": "250,000.00", "medicare_tax": "4,075.00"}
    assert by_rule(validate_document(make_doc(DocType.W2, values), 2025),
                   "w2_medicare_tax_ratio") == []
    bad = {**W2_OK, "medicare_tax": "900.00"}
    [flag] = by_rule(validate_document(make_doc(DocType.W2, bad), 2025), "w2_medicare_tax_ratio")
    assert flag.severity == FlagSeverity.WARN


def test_withholding_greater_than_wages():
    bad = {**W2_OK, "federal_withholding": "60,000.00"}
    [flag] = by_rule(validate_document(make_doc(DocType.W2, bad), 2025),
                     "w2_withholding_gt_wages")
    assert flag.severity == FlagSeverity.WARN
    assert len(flag.related_field_ids) == 2


# --- 1099-R / 1099-DIV ---------------------------------------------------------------

R_BASE = {"payer_name": "P", "payer_tin": "12-3456789", "recipient_tin": "XXX-XX-1234",
          "distribution_code": "7"}


def test_r_taxable_greater_than_gross():
    bad = make_doc(DocType.FORM_1099_R, {**R_BASE, "gross_distribution": "100.00",
                                         "taxable_amount": "200.00"})
    [flag] = by_rule(validate_document(bad, 2025), "r_taxable_gt_gross")
    assert flag.severity == FlagSeverity.ERROR
    ok = make_doc(DocType.FORM_1099_R, {**R_BASE, "gross_distribution": "100.00",
                                        "taxable_amount": "100.00"})
    assert validate_document(ok, 2025) == []


def test_div_qualified_greater_than_ordinary():
    base = {"payer_name": "P", "payer_tin": "12-3456789", "recipient_tin": "XXX-XX-1234"}
    bad = make_doc(DocType.FORM_1099_DIV, {**base, "ordinary_dividends": "10.00",
                                           "qualified_dividends": "20.00"})
    [flag] = by_rule(validate_document(bad, 2025), "div_qualified_gt_ordinary")
    assert flag.severity == FlagSeverity.ERROR
    ok = make_doc(DocType.FORM_1099_DIV, {**base, "ordinary_dividends": "20.00",
                                          "qualified_dividends": "20.00"})
    assert validate_document(ok, 2025) == []


def test_classified_other_is_info():
    [flag] = validate_document(make_doc(DocType.OTHER, {}), 2025)
    assert flag.rule_key == "classified_other" and flag.severity == FlagSeverity.INFO
    assert not flag.caps_confidence


def test_types_without_schema_have_no_field_rules():
    assert validate_document(make_doc(DocType.K1_FACE, {}), 2025) == []


# --- engagement rules ------------------------------------------------------------------


def run(docs, pages=(), expected=(), year=2025, names=None):
    return validate_engagement(year, docs, list(pages), list(expected), names or {})


def test_tax_year_mismatch():
    result = run([make_doc(DocType.W2, W2_OK, tax_year=2024)])
    [flag] = by_rule(result.flags, "tax_year_mismatch")
    assert flag.severity == FlagSeverity.ERROR
    assert by_rule(run([make_doc(DocType.W2, W2_OK)]).flags, "tax_year_mismatch") == []
    assert by_rule(run([make_doc(DocType.W2, W2_OK, tax_year=None)]).flags,
                   "tax_year_mismatch") == []


def test_tax_year_mismatch_flags_are_distinct_per_document():
    docs = [make_doc(DocType.OTHER, {}, tax_year=2024, doc_id=str(uuid.uuid4()))
            for _ in range(2)]
    assert len(by_rule(run(docs).flags, "tax_year_mismatch")) == 2


def test_duplicate_documents():
    a = make_doc(DocType.W2, W2_OK, doc_id="aaaaaaaa-1")
    b = make_doc(DocType.W2, W2_OK, doc_id="bbbbbbbb-2")
    [flag] = by_rule(run([a, b]).flags, "duplicate_document")
    assert flag.severity == FlagSeverity.WARN
    assert "wages-aaaaaaaa-1" in flag.related_field_ids
    assert "wages-bbbbbbbb-2" in flag.related_field_ids
    c = make_doc(DocType.W2, {**W2_OK, "wages": "50,000.01"}, doc_id="cccccccc-3")
    assert by_rule(run([a, c]).flags, "duplicate_document") == []


def _expected(doc_type, payer=None, status=ExpectedDocumentStatus.EXPECTED, source="prior_year"):
    return ExpectedFacts(str(uuid.uuid4()), doc_type, payer, status, source)


def test_expected_missing_and_received():
    w2 = make_doc(DocType.W2, W2_OK, doc_id="w2doc")
    want_w2 = _expected(DocType.W2, "Sample Employer")
    want_int = _expected(DocType.FORM_1099_INT)
    waived = _expected(DocType.FORM_1098, status=ExpectedDocumentStatus.WAIVED)
    result = run([w2], expected=[want_w2, want_int, waived],
                 names={"w2doc": "SAMPLE EMPLOYER INC"})
    assert result.received_expected_ids == {want_w2.id}
    [flag] = by_rule(result.flags, "expected_missing")
    assert flag.severity == FlagSeverity.WARN and "1099-INT" in flag.message


def test_expected_payer_mismatch_stays_missing():
    w2 = make_doc(DocType.W2, W2_OK, doc_id="w2doc")
    result = run([w2], expected=[_expected(DocType.W2, "Other Corp")],
                 names={"w2doc": "SAMPLE EMPLOYER INC"})
    assert result.received_expected_ids == frozenset()
    assert by_rule(result.flags, "expected_missing")


def test_one_document_satisfies_one_expectation():
    w2 = make_doc(DocType.W2, W2_OK)
    result = run([w2], expected=[_expected(DocType.W2), _expected(DocType.W2)])
    assert len(result.received_expected_ids) == 1
    [flag] = by_rule(result.flags, "expected_missing")
    assert flag.message.startswith("1 expected W-2")


def test_low_quality_pages():
    pages = [PageFacts("p1", DocType.W2, 0.1), PageFacts("p2", DocType.BLANK, 0.0),
             PageFacts("p3", DocType.W2, 0.9), PageFacts("p4", DocType.W2, None)]
    [flag] = by_rule(run([], pages=pages).flags, "low_quality_page")
    assert flag.severity == FlagSeverity.WARN and flag.message.startswith("1 page")
    assert by_rule(run([], pages=pages[2:]).flags, "low_quality_page") == []


def test_messages_never_contain_values():
    values = {**W2_OK, "recipient_tin": "000-12-3456", "ss_tax": "1,234.56",
              "federal_withholding": "99,999.99", "state_tax": "(77.77)"}
    flags = run([make_doc(DocType.W2, values, tax_year=2024)]).flags
    assert flags
    blob = " ".join(f.message for f in flags)
    for value in ("000-12-3456", "1,234.56", "1234.56", "99,999.99", "77.77", "SAMPLE"):
        assert value not in blob
