import pytest
from app.devtools import synthetic_docs as sd
from app.models.enums import DocType
from app.models.firm import Firm
from app.repos.llm_calls import list_llm_calls
from app.schemas.doctypes import get_schema
from app.services.llm import FakeLLMClient, get_llm

from tests.pipeline_helpers import CONTENT_PNG, WHITE_PNG


@pytest.fixture
async def firm_id(db_session):
    firm = Firm(name="Fake LLM Firm")
    db_session.add(firm)
    await db_session.flush()
    return firm.id


@pytest.mark.parametrize("doc_type", list(sd.MAKERS), ids=lambda d: d.value)
async def test_fake_classifies_and_extracts_every_synthetic_type(db_session, firm_id, doc_type):
    llm = FakeLLMClient()
    texts = sd.extract_page_texts(sd.MAKERS[doc_type](tax_year=2025))
    results = [await llm.classify_page(db_session, firm_id, image_png=CONTENT_PNG, text_layer=t)
               for t in texts]
    assert [r.doc_type for r in results] == [doc_type] * len(texts)
    assert results[0].tax_year == 2025
    assert not results[0].is_continuation
    assert all(r.is_continuation for r in results[1:])
    defaults = sd.default_values(doc_type)
    assert results[0].payer_hint == defaults.get("payer_name")

    schema = get_schema(doc_type)
    extraction = await llm.extract_fields(
        db_session, firm_id, doc_type=doc_type, schema=schema,
        images_png=[CONTENT_PNG] * len(texts), text_layers=texts,
    )
    assert set(extraction.fields) == set(schema.keys())
    for key, expected in defaults.items():
        got = extraction.fields[key]
        if expected is None:
            assert got.status == "blank", key
            assert got.value is None
        else:
            assert got.status == "present", key
            assert got.value == expected, key
    assert extraction.payer_name == defaults.get("payer_name")
    assert extraction.tax_year == 2025


async def test_multi_page_1099b_reports_source_page(db_session, firm_id):
    texts = sd.extract_page_texts(sd.make_1099_b())
    assert len(texts) == 2
    schema = get_schema(DocType.FORM_1099_B)
    result = await FakeLLMClient().extract_fields(
        db_session, firm_id, doc_type=DocType.FORM_1099_B, schema=schema,
        images_png=[CONTENT_PNG, CONTENT_PNG], text_layers=texts)
    assert result.fields["payer_name"].page_index == 0
    assert result.fields["total_proceeds"].page_index == 1


async def test_unreadable_marker_and_overrides(db_session, firm_id):
    texts = sd.extract_page_texts(sd.make_w2(wages=sd.UNREADABLE, ss_tips="1.00",
                                             tax_year=2024))
    llm = FakeLLMClient()
    page = await llm.classify_page(db_session, firm_id, image_png=CONTENT_PNG,
                                   text_layer=texts[0])
    assert page.tax_year == 2024
    result = await llm.extract_fields(db_session, firm_id, doc_type=DocType.W2,
                                      schema=get_schema(DocType.W2), images_png=[CONTENT_PNG],
                                      text_layers=texts)
    assert result.fields["wages"].status == "unreadable"
    assert result.fields["wages"].confidence == 0.0
    assert result.fields["ss_tips"].value == "1.00"


def test_unknown_override_key_is_rejected():
    with pytest.raises(ValueError, match="unknown field keys"):
        sd.make_w2(wagez="1")


async def test_blank_page_and_scans_without_text(db_session, firm_id):
    llm = FakeLLMClient()
    [blank_text] = sd.extract_page_texts(sd.make_blank_page())
    assert blank_text.strip() == ""
    blank = await llm.classify_page(db_session, firm_id, image_png=WHITE_PNG,
                                    text_layer=blank_text)
    assert blank.doc_type == DocType.BLANK
    scan = await llm.classify_page(db_session, firm_id, image_png=CONTENT_PNG, text_layer="")
    assert scan.doc_type == DocType.OTHER
    garbage = await llm.classify_page(db_session, firm_id, image_png=b"not a png", text_layer="")
    assert garbage.doc_type == DocType.BLANK


async def test_ambiguous_or_unknown_text_is_other(db_session, firm_id):
    llm = FakeLLMClient()
    two = await llm.classify_page(db_session, firm_id, image_png=CONTENT_PNG,
                                  text_layer="Form W-2\nForm 1099-INT")
    assert two.doc_type == DocType.OTHER
    unknown = await llm.classify_page(db_session, firm_id, image_png=CONTENT_PNG,
                                      text_layer="Grocery list: eggs")
    assert unknown.doc_type == DocType.OTHER and unknown.payer_hint is None


async def test_other_keyword_types(db_session, firm_id):
    llm = FakeLLMClient()
    cases = {
        "Consolidated Form 1099 1099-DIV 1099-INT 1099-B": DocType.BROKERAGE_PACKET,
        "Schedule K-1 (Form 1065)": DocType.K1_FACE,
        "2025 Property Tax Bill": DocType.PROPERTY_TAX,
        "Donation Receipt - thank you": DocType.CHARITABLE_RECEIPT,
        "Form 1040 U.S. Individual Income Tax Return": DocType.PRIOR_YEAR_RETURN,
        "DRIVER LICENSE": DocType.ID_DOCUMENT,
    }
    for text, expected in cases.items():
        result = await llm.classify_page(db_session, firm_id, image_png=CONTENT_PNG,
                                         text_layer=text)
        assert result.doc_type == expected, text


async def test_fake_writes_llm_call_rows(db_session):
    from tests.pipeline_helpers import make_engagement

    fx = await make_engagement(db_session)
    llm = FakeLLMClient()
    await llm.classify_page(db_session, fx.firm_id, image_png=WHITE_PNG, text_layer="",
                            engagement_id=fx.engagement.id)
    await llm.extract_fields(db_session, fx.firm_id, doc_type=DocType.W2,
                             schema=get_schema(DocType.W2), images_png=[WHITE_PNG],
                             text_layers=[""], engagement_id=fx.engagement.id)
    calls = await list_llm_calls(db_session, fx.firm_id)
    assert sorted(c.purpose for c in calls) == ["classify", "extract"]
    assert all(c.model == "fake" and c.input_tokens == 0 and c.output_tokens == 0 for c in calls)
    assert all(c.engagement_id == fx.engagement.id for c in calls)


async def test_no_text_extraction_marks_everything_unreadable(db_session, firm_id):
    result = await FakeLLMClient().extract_fields(
        db_session, firm_id, doc_type=DocType.W2, schema=get_schema(DocType.W2),
        images_png=[CONTENT_PNG], text_layers=[""])
    assert {f.status for f in result.fields.values()} == {"unreadable"}


def test_get_llm_follows_settings(monkeypatch):
    from app.config import get_settings
    from app.services.llm import AnthropicLLMClient

    monkeypatch.setattr(get_settings(), "llm_provider", "fake")
    assert isinstance(get_llm(), FakeLLMClient)
    monkeypatch.setattr(get_settings(), "llm_provider", "anthropic")
    assert isinstance(get_llm(), AnthropicLLMClient)
