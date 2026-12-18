"""scripts/eval.py: the labeled set and scoring, run against the fake client."""

import pytest
from app.models.firm import Firm
from app.services.llm import FakeLLMClient
from scripts.eval import build_cases, eval_classify, eval_extract


@pytest.fixture
async def firm_id(db_session):
    firm = Firm(name="Eval Firm")
    db_session.add(firm)
    await db_session.flush()
    return firm.id


async def test_eval_harness_scores_fake_client(db_session, firm_id) -> None:
    cases = [c for c in build_cases() if c.name.startswith(("W2/", "1099-B/", "BLANK/"))]
    llm = FakeLLMClient()

    classify = await eval_classify(llm, db_session, firm_id, cases)
    # W-2: default, 2024, blank boxes, illegible (4 pages); two 2-page 1099-Bs; a blank.
    assert classify["pages"] == 9
    assert classify["doc_type_accuracy"] == 1.0
    assert classify["continuation_accuracy"] == 1.0

    extract = await eval_extract(llm, db_session, firm_id, cases)
    assert extract["field_accuracy"] == 1.0
    assert extract["guessed"] == 0
    # The illegible case is scored as "unreadable", never as a value.
    illegible = [r for r in extract["cases"] if r["case"] == "W2/illegible-wages"]
    assert {r["expected_status"] for r in illegible if r["key"] == "wages"} == {"unreadable"}
    # The report carries keys and statuses, never printed values.
    assert "value" not in extract["cases"][0]
