"""AnthropicLLMClient against a stub SDK client. No network: these check the request
shape, response handling and logging, not the live API."""

import base64
import json
import logging
from types import SimpleNamespace

import anthropic
import httpx
import pytest
from app.models.enums import DocType
from app.models.firm import Firm
from app.repos.llm_calls import list_llm_calls
from app.schemas.doctypes import get_schema
from app.services.llm import (
    CLASSIFY_MAX_TOKENS,
    EXTRACT_MAX_TOKENS,
    AnthropicLLMClient,
    LLMBadOutput,
    LLMOutputTruncated,
    LLMUnavailable,
)

SECRET = "987-65-4321-SECRET-VALUE"


class StubMessages:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def stub_sdk(*responses):
    messages = StubMessages(responses)
    return SimpleNamespace(beta=SimpleNamespace(messages=messages)), messages


def response(payload=None, *, stop_reason="end_turn", category=None, text=None, model=None):
    body = text if text is not None else json.dumps(payload)
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=body)],
        stop_reason=stop_reason,
        stop_details=SimpleNamespace(type="refusal", category=category) if category else None,
        usage=SimpleNamespace(input_tokens=1200, output_tokens=80),
        model=model or "claude-opus-5-5",
    )


@pytest.fixture
async def firm_id(db_session):
    firm = Firm(name="Anthropic Stub Firm")
    db_session.add(firm)
    await db_session.flush()
    return firm.id


@pytest.fixture(autouse=True)
def _capture_all_logs(caplog):
    caplog.set_level(logging.DEBUG)


def classify_payload(**overrides):
    payload = {"doc_type": "W2", "tax_year": 2025, "payer_name": "SAMPLE EMPLOYER INC",
               "is_continuation": False, "confidence": 0.93}
    payload.update(overrides)
    return payload


def assert_strict_schema(schema):
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])
    for prop in schema["properties"].values():
        if prop.get("type") == "object":
            assert_strict_schema(prop)
        for option in prop.get("anyOf", []):
            if option.get("type") == "object":
                assert_strict_schema(option)


async def test_classify_request_shape(db_session, firm_id):
    sdk, messages = stub_sdk(response(classify_payload()))
    client = AnthropicLLMClient(client=sdk)
    png = b"\x89PNG fake bytes"
    result = await client.classify_page(db_session, firm_id, image_png=png, text_layer=SECRET)

    [call] = messages.calls
    assert call["model"] == "claude-opus-5-5"
    assert call["max_tokens"] == CLASSIFY_MAX_TOKENS
    assert "thinking" not in call
    assert "tool_choice" not in call and "tools" not in call
    assert call["output_config"]["effort"] == "low"
    fmt = call["output_config"]["format"]
    assert fmt["type"] == "json_schema"
    assert_strict_schema(fmt["schema"])
    assert set(fmt["schema"]["properties"]["doc_type"]["enum"]) == {t.value for t in DocType}
    assert call["betas"] == ["server-side-fallback-2026-07-01"]
    assert call["fallbacks"] == "default"
    [message] = call["messages"]
    assert message["role"] == "user"  # no assistant prefill
    first, *_, last = message["content"]
    assert first == {"type": "image", "source": {
        "type": "base64", "media_type": "image/png", "data": base64.b64encode(png).decode()}}
    assert last["type"] == "text"
    assert "OTHER" in call["system"] and "Never invent" in call["system"]

    assert result.doc_type == DocType.W2
    assert result.tax_year == 2025
    assert result.payer_hint == "SAMPLE EMPLOYER INC"
    assert result.confidence == pytest.approx(0.93)


async def test_classify_writes_llm_call_row(db_session):
    from tests.pipeline_helpers import make_engagement

    fx = await make_engagement(db_session)
    sdk, _ = stub_sdk(response(classify_payload()))
    await AnthropicLLMClient(client=sdk).classify_page(
        db_session, fx.firm_id, image_png=b"x", text_layer="", engagement_id=fx.engagement.id)
    [call] = await list_llm_calls(db_session, fx.firm_id)
    assert (call.purpose, call.model, call.input_tokens, call.output_tokens) == (
        "classify", "claude-opus-5-5", 1200, 80)
    assert call.engagement_id == fx.engagement.id
    assert call.latency_ms >= 0


async def test_classify_sanitizes_output(db_session, firm_id):
    sdk, _ = stub_sdk(response(classify_payload(doc_type="W-2G", confidence=1.0,
                                                tax_year=1492, payer_name="  ")))
    result = await AnthropicLLMClient(client=sdk).classify_page(
        db_session, firm_id, image_png=b"x", text_layer="")
    assert result.doc_type == DocType.OTHER
    assert result.confidence == 0.99  # 1.0 is reserved for humans
    assert result.tax_year is None
    assert result.payer_hint is None


async def test_refusal_is_unclassifiable_and_logs_only_category(db_session, firm_id, caplog):
    sdk, _ = stub_sdk(response(text=f"I can't help with {SECRET}", stop_reason="refusal",
                               category="cyber"))
    result = await AnthropicLLMClient(client=sdk).classify_page(
        db_session, firm_id, image_png=b"x", text_layer=SECRET)
    assert result.doc_type == DocType.OTHER and result.confidence == 0.0
    assert "category=cyber" in caplog.text
    assert SECRET not in caplog.text
    assert len(await list_llm_calls(db_session, firm_id)) == 1


async def test_max_tokens_raises_typed_error_after_recording(db_session, firm_id):
    sdk, _ = stub_sdk(response(text='{"doc_type": "W', stop_reason="max_tokens"))
    with pytest.raises(LLMOutputTruncated):
        await AnthropicLLMClient(client=sdk).classify_page(db_session, firm_id, image_png=b"x",
                                                           text_layer="")
    assert len(await list_llm_calls(db_session, firm_id)) == 1


async def test_bad_json_raises(db_session, firm_id):
    sdk, _ = stub_sdk(response(text="not json"))
    with pytest.raises(LLMBadOutput):
        await AnthropicLLMClient(client=sdk).classify_page(db_session, firm_id, image_png=b"x",
                                                           text_layer="")


def _request():
    return httpx.Request("POST", "https://api.anthropic.com/v1/messages")


@pytest.mark.parametrize(
    "error",
    [
        anthropic.RateLimitError("slow down", response=httpx.Response(429, request=_request()),
                                 body=None),
        anthropic.InternalServerError("boom", response=httpx.Response(500, request=_request()),
                                      body=None),
        anthropic.APIConnectionError(request=_request()),
    ],
    ids=["rate_limit", "status", "connection"],
)
async def test_api_errors_become_llm_unavailable(db_session, firm_id, error):
    sdk, _ = stub_sdk(error)
    with pytest.raises(LLMUnavailable) as info:
        await AnthropicLLMClient(client=sdk).classify_page(db_session, firm_id, image_png=b"x",
                                                           text_layer="")
    assert info.value.__cause__ is None and info.value.__suppress_context__


def extraction_payload():
    return {
        "payer_name": "SAMPLE EMPLOYER INC",
        "tax_year": 2025,
        "fields": {
            "wages": {"status": "present", "value": f"52,345.67 {SECRET}", "confidence": 0.9,
                      "page": 1, "bbox": {"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.05}},
            "ss_wages": {"status": "present", "value": "1.00", "confidence": 0.9, "page": 2,
                         "bbox": {"x": 0.9, "y": 0.2, "w": 0.3, "h": 0.05}},
            "ss_tips": {"status": "blank", "value": None, "confidence": 0.8, "page": 1},
            "federal_withholding": {"status": "unreadable", "value": None, "confidence": 0.4,
                                    "page": 7},
            "payer_tin": {"status": "present", "value": "", "confidence": 0.9, "page": None},
        },
    }


async def test_extract_request_and_parsing(db_session, firm_id, caplog):
    sdk, messages = stub_sdk(response(extraction_payload()))
    schema = get_schema(DocType.W2)
    result = await AnthropicLLMClient(client=sdk).extract_fields(
        db_session, firm_id, doc_type=DocType.W2, schema=schema, images_png=[b"a", b"b"],
        text_layers=[SECRET, ""])

    [call] = messages.calls
    assert call["max_tokens"] == EXTRACT_MAX_TOKENS
    assert "thinking" not in call
    fmt_schema = call["output_config"]["format"]["schema"]
    assert_strict_schema(fmt_schema)
    assert set(fmt_schema["properties"]["fields"]["properties"]) == set(schema.keys())
    field_shape = fmt_schema["properties"]["fields"]["properties"]["wages"]
    assert field_shape["properties"]["status"]["enum"] == ["present", "blank", "unreadable"]
    content = call["messages"][0]["content"]
    assert [b["type"] for b in content[:2]] == ["image", "image"]
    assert content[-1]["type"] == "text" and "wages" in content[-1]["text"]
    assert "never guess" in call["system"].lower()
    assert "exactly as printed" in call["system"]

    assert result.payer_name == "SAMPLE EMPLOYER INC"
    wages = result.fields["wages"]
    assert (wages.status, wages.page_index) == ("present", 0)
    assert wages.bbox_norm == {"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.05}
    assert result.fields["ss_wages"].bbox_norm is None  # runs off the page: dropped
    assert "bbox" in field_shape["properties"]
    assert result.fields["ss_tips"].status == "blank"
    unreadable = result.fields["federal_withholding"]
    assert (unreadable.status, unreadable.confidence, unreadable.page_index) == (
        "unreadable", 0.0, None)
    assert result.fields["payer_tin"].status == "unreadable"  # "present" with no value
    assert result.fields["state"].status == "unreadable"  # missing from the output
    assert SECRET not in caplog.text
    [row] = await list_llm_calls(db_session, firm_id)
    assert row.purpose == "extract"


async def test_extract_refusal_returns_all_unreadable(db_session, firm_id):
    sdk, _ = stub_sdk(response(text="", stop_reason="refusal", category=None))
    schema = get_schema(DocType.FORM_1099_INT)
    result = await AnthropicLLMClient(client=sdk).extract_fields(
        db_session, firm_id, doc_type=DocType.FORM_1099_INT, schema=schema, images_png=[b"a"],
        text_layers=[""])
    assert {f.status for f in result.fields.values()} == {"unreadable"}
    assert set(result.fields) == set(schema.keys())


async def test_fallback_model_is_recorded(db_session, firm_id):
    sdk, _ = stub_sdk(response(classify_payload(), model="claude-opus-4-8"))
    await AnthropicLLMClient(client=sdk).classify_page(db_session, firm_id, image_png=b"x",
                                                       text_layer="")
    [row] = await list_llm_calls(db_session, firm_id)
    assert row.model == "claude-opus-4-8"


@pytest.mark.parametrize(
    ("raw", "ok"),
    [
        ({"x": 0, "y": 0, "w": 1, "h": 1}, True),
        ({"x": 0.5, "y": 0.5, "w": 0.5005, "h": 0.1}, True),  # rounding slack
        ({"x": -0.1, "y": 0, "w": 0.2, "h": 0.2}, False),
        ({"x": 0.1, "y": 0.1, "w": 0, "h": 0.2}, False),
        ({"x": 0.8, "y": 0.1, "w": 0.3, "h": 0.2}, False),
        ({"x": 0.1, "y": 0.1, "w": 0.2}, False),
        ({"x": True, "y": 0.1, "w": 0.2, "h": 0.2}, False),
        ({"x": "a", "y": 0.1, "w": 0.2, "h": 0.2}, False),
        (None, False),
    ],
)
def test_clean_bbox(raw, ok):
    from app.services.llm import clean_bbox

    assert (clean_bbox(raw) is not None) is ok
