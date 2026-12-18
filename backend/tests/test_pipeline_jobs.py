import uuid
from datetime import UTC, datetime

import pytest
from app.devtools import synthetic_docs as sd
from app.jobs import assemble, classify, extract, pipeline, validate
from app.jobs.assemble import group_pages, run_assemble
from app.jobs.classify import run_classify
from app.jobs.extract import run_extract, run_extract_document
from app.jobs.validate import refresh_engagement_status, revalidate_engagement, run_validate
from app.models.enums import (
    DocType,
    DocumentStatus,
    EngagementStatus,
    ExpectedDocumentSource,
    ExpectedDocumentStatus,
    FlagSeverity,
    PageStatus,
    UploadStatus,
)
from app.models.expected_document import ExpectedDocument
from app.models.user import User
from app.repos.audit_log import list_audit_log
from app.repos.documents import list_documents_by_engagement
from app.repos.engagements import get_engagement
from app.repos.fields import list_fields_by_document
from app.repos.flags import list_flags_by_engagement
from app.repos.llm_calls import list_llm_calls
from app.repos.pages import list_pages_by_upload
from app.services.llm import FakeLLMClient, LLMUnavailable
from app.services.pipeline_runner import run_pipeline_inline
from app.services.storage import InMemoryStorage
from app.services.validation import CONFIDENCE_CAP

from tests.pipeline_helpers import add_upload, make_engagement

LLM = FakeLLMClient()


@pytest.fixture
def mem() -> InMemoryStorage:
    return InMemoryStorage()


@pytest.fixture
async def fx(db_session):
    return await make_engagement(db_session)


async def docs_of(session, fx):
    docs = await list_documents_by_engagement(session, fx.firm_id, fx.engagement.id)
    return sorted(docs, key=lambda d: d.doc_type.value)


async def fields_of(session, fx, doc):
    return {f.field_key: f for f in await list_fields_by_document(session, fx.firm_id, doc.id)}


async def flags_of(session, fx):
    return await list_flags_by_engagement(session, fx.firm_id, fx.engagement.id)


async def stages(session, fx, upload, storage, *names):
    fns = {"classify": run_classify, "assemble": run_assemble, "extract": run_extract,
           "validate": run_validate}
    for name in names:
        assert await fns[name](session, fx.firm_id, upload.id, storage, LLM)


async def make_user(session, fx):
    user = User(firm_id=fx.firm_id, email=f"{uuid.uuid4().hex}@example.com",
                password_hash="not-a-real-hash", role="preparer")  # noqa: S106
    session.add(user)
    await session.flush()
    return user


# --- classify ----------------------------------------------------------------------


async def test_classify_sets_page_fields_and_is_idempotent(db_session, fx, mem):
    upload, pages = await add_upload(db_session, mem, fx,
                                     sd.combine_pdfs(sd.make_w2(), sd.make_blank_page()))
    await stages(db_session, fx, upload, mem, "classify")
    w2, blank = await list_pages_by_upload(db_session, fx.firm_id, upload.id)
    assert (w2.doc_type, w2.status, w2.tax_year_detected) == (DocType.W2, "classified", 2025)
    assert w2.payer_hint == "SAMPLE EMPLOYER INC"
    assert w2.classify_confidence < 1.0
    assert blank.doc_type == DocType.BLANK
    assert len(await list_llm_calls(db_session, fx.firm_id)) == 2

    await stages(db_session, fx, upload, mem, "classify")
    assert len(await list_llm_calls(db_session, fx.firm_id)) == 2  # nothing re-sent


async def test_classify_never_overwrites_manual_classification(db_session, fx, mem):
    upload, [page] = await add_upload(db_session, mem, fx, sd.make_w2())
    page.status, page.doc_type, page.classify_confidence = (
        PageStatus.CLASSIFIED, DocType.FORM_1099_INT, 1.0)
    await stages(db_session, fx, upload, mem, "classify")
    assert page.doc_type == DocType.FORM_1099_INT


async def test_classify_llm_failure_marks_other_and_retries_later(db_session, fx, mem):
    class Broken(FakeLLMClient):
        async def classify_page(self, *a, **k):
            raise LLMUnavailable("down")

    upload, [page] = await add_upload(db_session, mem, fx, sd.make_w2())
    await run_classify(db_session, fx.firm_id, upload.id, mem, Broken())
    assert (page.doc_type, page.classify_confidence) == (DocType.OTHER, 0.0)
    await stages(db_session, fx, upload, mem, "classify")
    assert page.doc_type == DocType.W2


async def test_stages_are_firm_scoped(db_session, fx, mem):
    upload, _ = await add_upload(db_session, mem, fx, sd.make_w2())
    other = uuid.uuid4()
    for stage in (run_classify, run_assemble, run_extract, run_validate):
        assert await stage(db_session, other, upload.id, mem, LLM) is False


# --- assemble ------------------------------------------------------------------------


def test_group_pages_rules():
    from types import SimpleNamespace as P

    pages = [
        P(page_number=1, doc_type=DocType.FORM_1099_B, is_continuation=False),
        P(page_number=2, doc_type=DocType.BLANK, is_continuation=False),
        P(page_number=3, doc_type=DocType.FORM_1099_B, is_continuation=True),
        P(page_number=4, doc_type=DocType.W2, is_continuation=True),  # type differs
        P(page_number=5, doc_type=DocType.BROKERAGE_PACKET, is_continuation=False),
        P(page_number=6, doc_type=DocType.BROKERAGE_PACKET, is_continuation=False),
        P(page_number=7, doc_type=DocType.FORM_1099_DIV, is_continuation=True),
        P(page_number=8, doc_type=None, is_continuation=False),
        P(page_number=9, doc_type=DocType.W2, is_continuation=False),
    ]
    groups = [[p.page_number for p in g] for g in group_pages(pages)]
    assert groups == [[1, 3], [4], [5, 6, 7], [9]]


async def test_assemble_groups_and_keeps_documents_on_rerun(db_session, fx, mem):
    pdf = sd.combine_pdfs(sd.make_1099_b(), sd.make_blank_page(), sd.make_w2())
    upload, pages = await add_upload(db_session, mem, fx, pdf)
    await stages(db_session, fx, upload, mem, "classify", "assemble")
    b, w2 = await docs_of(db_session, fx)
    assert (b.doc_type, w2.doc_type) == (DocType.FORM_1099_B, DocType.W2)
    assert b.page_ids == [str(pages[0].id), str(pages[1].id)]
    assert b.confidence == pytest.approx(min(pages[0].classify_confidence,
                                             pages[1].classify_confidence))
    assert b.payer_name == "SAMPLE BROKERAGE LLC" and b.tax_year_detected == 2025
    assert b.status == DocumentStatus.CLASSIFIED

    await stages(db_session, fx, upload, mem, "assemble")
    assert {d.id for d in await docs_of(db_session, fx)} == {b.id, w2.id}


async def test_rerun_preserves_human_work_and_rebuilds_changed_groups(db_session, fx, mem):
    upload, pages = await add_upload(db_session, mem, fx,
                                     sd.combine_pdfs(sd.make_w2(), sd.make_1099_b()))
    await stages(db_session, fx, upload, mem, "classify", "assemble", "extract", "validate")
    b, w2 = await docs_of(db_session, fx)
    user = await make_user(db_session, fx)
    wages = (await fields_of(db_session, fx, w2))["wages"]
    wages.verified_by, wages.verified_at, wages.corrected_value = (
        user.id, datetime.now(UTC), "52,345.68")

    pages[2].is_continuation = False  # the 1099-B splits into two documents
    await stages(db_session, fx, upload, mem, "assemble", "extract", "validate")
    docs = await docs_of(db_session, fx)
    assert w2.id in {d.id for d in docs}
    assert b.id not in {d.id for d in docs}
    assert len(docs) == 3
    kept = (await fields_of(db_session, fx, w2))["wages"]
    assert (kept.id, kept.verified_by, kept.corrected_value) == (wages.id, user.id, "52,345.68")


async def test_manual_reclassify_rebuilds_untouched_document(db_session, fx, mem):
    upload, [page] = await add_upload(db_session, mem, fx, sd.make_w2())
    await stages(db_session, fx, upload, mem, "classify", "assemble", "extract", "validate")
    [doc] = await docs_of(db_session, fx)
    page.doc_type, page.classify_confidence = DocType.FORM_1099_NEC, 1.0
    await stages(db_session, fx, upload, mem, "assemble", "extract", "validate")
    [rebuilt] = await docs_of(db_session, fx)
    assert rebuilt.id != doc.id and rebuilt.doc_type == DocType.FORM_1099_NEC
    assert rebuilt.status == DocumentStatus.EXTRACTED


async def test_manual_reclassify_keeps_human_touched_document(db_session, fx, mem):
    upload, [page] = await add_upload(db_session, mem, fx, sd.make_w2())
    await stages(db_session, fx, upload, mem, "classify", "assemble", "extract")
    [doc] = await docs_of(db_session, fx)
    doc.status = DocumentStatus.VERIFIED
    page.doc_type, page.classify_confidence = DocType.FORM_1099_NEC, 1.0
    await stages(db_session, fx, upload, mem, "assemble")
    [same] = await docs_of(db_session, fx)
    assert same.id == doc.id and same.doc_type == DocType.W2


# --- extract -----------------------------------------------------------------------


async def test_extract_stores_present_and_unreadable_but_not_blank(db_session, fx, mem):
    upload, _ = await add_upload(db_session, mem, fx, sd.make_w2(ss_tips=sd.UNREADABLE))
    await stages(db_session, fx, upload, mem, "classify", "assemble", "extract")
    [doc] = await docs_of(db_session, fx)
    assert doc.status == DocumentStatus.EXTRACTED
    fields = await fields_of(db_session, fx, doc)
    present = {k for k, v in sd.default_values(DocType.W2).items() if v is not None}
    assert set(fields) == present | {"ss_tips"}
    assert "allocated_tips" not in fields  # blank box: no row
    tips = fields["ss_tips"]
    assert (tips.value_raw, tips.confidence, tips.value_normalized) == ("", 0.0, None)
    wages = fields["wages"]
    assert (wages.value_raw, wages.value_normalized) == ("52,345.67", "52345.67")
    assert fields["payer_tin"].value_normalized == "12-3456780"
    assert fields["retirement_plan"].value_normalized == "true"
    assert all(f.verified_by is None and f.corrected_value is None for f in fields.values())


async def test_extract_source_page_and_idempotency(db_session, fx, mem):
    upload, pages = await add_upload(db_session, mem, fx, sd.make_1099_b())
    await stages(db_session, fx, upload, mem, "classify", "assemble", "extract")
    [doc] = await docs_of(db_session, fx)
    fields = await fields_of(db_session, fx, doc)
    assert fields["payer_name"].source_page_id == pages[0].id
    assert fields["total_proceeds"].source_page_id == pages[1].id
    before = {f.id for f in fields.values()}
    calls = len(await list_llm_calls(db_session, fx.firm_id))
    await stages(db_session, fx, upload, mem, "extract")
    assert {f.id for f in (await fields_of(db_session, fx, doc)).values()} == before
    assert len(await list_llm_calls(db_session, fx.firm_id)) == calls


async def test_extract_types_without_schema(db_session, fx, mem):
    upload, [page] = await add_upload(db_session, mem, fx, sd.make_w2())
    await stages(db_session, fx, upload, mem, "classify")
    page.doc_type = DocType.K1_FACE
    await stages(db_session, fx, upload, mem, "assemble", "extract")
    [doc] = await docs_of(db_session, fx)
    assert doc.status == DocumentStatus.EXTRACTED
    assert await fields_of(db_session, fx, doc) == {}


async def test_extract_llm_failure_stores_every_field_unreadable(db_session, fx, mem):
    class Broken(FakeLLMClient):
        async def extract_fields(self, *a, **k):
            raise LLMUnavailable("down")

    upload, _ = await add_upload(db_session, mem, fx, sd.make_1099_int())
    await stages(db_session, fx, upload, mem, "classify", "assemble")
    await run_extract(db_session, fx.firm_id, upload.id, mem, Broken())
    [doc] = await docs_of(db_session, fx)
    fields = await fields_of(db_session, fx, doc)
    assert len(fields) == len(sd.default_values(DocType.FORM_1099_INT))
    assert {(f.value_raw, f.confidence) for f in fields.values()} == {("", 0.0)}


async def test_run_extract_document_after_doc_type_change(db_session, fx, mem):
    upload, _ = await add_upload(db_session, mem, fx, sd.make_1099_nec())
    await stages(db_session, fx, upload, mem, "classify", "assemble", "extract")
    [doc] = await docs_of(db_session, fx)
    for field in (await fields_of(db_session, fx, doc)).values():
        await db_session.delete(field)
    doc.doc_type, doc.status = DocType.FORM_1099_MISC, DocumentStatus.CLASSIFIED
    await db_session.flush()
    await run_extract_document(db_session, fx.firm_id, doc.id, mem, LLM)
    fields = await fields_of(db_session, fx, doc)
    assert doc.status == DocumentStatus.EXTRACTED
    assert {"payer_name", "payer_tin", "recipient_tin"} <= set(fields)
    assert "nonemployee_compensation" not in fields


# --- validate ----------------------------------------------------------------------


async def test_validate_flags_caps_and_upserts(db_session, fx, mem):
    upload, _ = await add_upload(db_session, mem, fx, sd.make_w2(ss_tax="1,000.00", wages=None))
    await stages(db_session, fx, upload, mem, "classify", "assemble", "extract", "validate")
    [doc] = await docs_of(db_session, fx)
    fields = await fields_of(db_session, fx, doc)
    flags = {f.rule_key: f for f in await flags_of(db_session, fx)}
    assert set(flags) == {"w2_ss_tax_ratio", "required_missing"}
    assert flags["required_missing"].severity == FlagSeverity.ERROR
    assert flags["required_missing"].related_field_ids == []
    ratio = flags["w2_ss_tax_ratio"]
    assert str(fields["ss_tax"].id) in ratio.related_field_ids
    assert fields["ss_tax"].confidence == CONFIDENCE_CAP
    assert fields["ss_wages"].confidence == CONFIDENCE_CAP
    assert fields["payer_name"].confidence > CONFIDENCE_CAP

    await stages(db_session, fx, upload, mem, "validate")
    again = await flags_of(db_session, fx)
    assert {f.id for f in again} == {f.id for f in flags.values()}


async def test_stale_flags_deleted_but_resolved_flags_kept(db_session, fx, mem):
    upload, _ = await add_upload(db_session, mem, fx,
                                 sd.make_w2(ss_tax="1,000.00", medicare_tax="1.00"))
    await stages(db_session, fx, upload, mem, "classify", "assemble", "extract", "validate")
    [doc] = await docs_of(db_session, fx)
    flags = {f.rule_key: f for f in await flags_of(db_session, fx)}
    user = await make_user(db_session, fx)
    resolved = flags["w2_medicare_tax_ratio"]
    resolved.resolved_by, resolved.resolution_note = user.id, "Checked against paystub."
    original_message = resolved.message

    fields = await fields_of(db_session, fx, doc)
    fields["ss_tax"].corrected_value = "3,410.00"
    fields["medicare_tax"].corrected_value = "797.50"
    await revalidate_engagement(db_session, fx.firm_id, fx.engagement.id)
    remaining = await flags_of(db_session, fx)
    assert [f.id for f in remaining] == [resolved.id]
    assert remaining[0].message == original_message
    assert remaining[0].resolved_by == user.id


async def test_rejected_documents_are_not_validated(db_session, fx, mem):
    upload, _ = await add_upload(db_session, mem, fx, sd.make_w2(wages=None))
    await stages(db_session, fx, upload, mem, "classify", "assemble", "extract", "validate")
    assert await flags_of(db_session, fx)
    [doc] = await docs_of(db_session, fx)
    doc.status = DocumentStatus.REJECTED
    await revalidate_engagement(db_session, fx.firm_id, fx.engagement.id)
    assert await flags_of(db_session, fx) == []


async def test_expected_documents_received_and_missing(db_session, fx, mem):
    want_w2 = ExpectedDocument(firm_id=fx.firm_id, engagement_id=fx.engagement.id,
                               doc_type=DocType.W2, payer_name="Sample Employer",
                               source=ExpectedDocumentSource.PRIOR_YEAR)
    want_1098 = ExpectedDocument(firm_id=fx.firm_id, engagement_id=fx.engagement.id,
                                 doc_type=DocType.FORM_1098, source=ExpectedDocumentSource.MANUAL)
    db_session.add_all([want_w2, want_1098])
    await db_session.flush()
    upload, _ = await add_upload(db_session, mem, fx, sd.make_w2())
    await stages(db_session, fx, upload, mem, "classify", "assemble", "extract", "validate")
    assert want_w2.status == ExpectedDocumentStatus.RECEIVED
    assert want_1098.status == ExpectedDocumentStatus.EXPECTED
    [flag] = await flags_of(db_session, fx)
    assert flag.rule_key == "expected_missing" and "1098" in flag.message


async def test_low_quality_and_tax_year_flags(db_session, fx, mem):
    upload, _ = await add_upload(db_session, mem, fx, sd.make_1099_int(tax_year=2024),
                                 quality=0.1)
    await stages(db_session, fx, upload, mem, "classify", "assemble", "extract", "validate")
    keys = {f.rule_key: f.severity for f in await flags_of(db_session, fx)}
    assert keys == {"low_quality_page": FlagSeverity.WARN,
                    "tax_year_mismatch": FlagSeverity.ERROR}


# --- engagement status ---------------------------------------------------------------


async def test_engagement_moves_to_review_only_when_everything_is_through(db_session, fx, mem):
    first, _ = await add_upload(db_session, mem, fx, sd.make_w2())
    second, _ = await add_upload(db_session, mem, fx, sd.make_1099_int())
    await stages(db_session, fx, first, mem, "classify", "assemble", "extract", "validate")
    assert fx.engagement.status == EngagementStatus.PROCESSING  # second not classified
    await stages(db_session, fx, second, mem, "classify", "assemble")
    await refresh_engagement_status(db_session, fx.firm_id, fx.engagement.id)
    assert fx.engagement.status == EngagementStatus.PROCESSING  # not extracted yet
    await stages(db_session, fx, second, mem, "extract", "validate")
    assert fx.engagement.status == EngagementStatus.REVIEW


@pytest.mark.parametrize("blocking", [UploadStatus.FAILED, UploadStatus.NEEDS_PASSWORD,
                                      UploadStatus.PROCESSING])
async def test_blocking_uploads_hold_engagement_in_processing(db_session, fx, mem, blocking):
    done, _ = await add_upload(db_session, mem, fx, sd.make_w2())
    stuck, _ = await add_upload(db_session, mem, fx, sd.make_1099_int())
    stuck.status = blocking
    await stages(db_session, fx, done, mem, "classify", "assemble", "extract", "validate")
    assert fx.engagement.status == EngagementStatus.PROCESSING


async def test_refresh_never_moves_complete_engagement(db_session, fx, mem):
    upload, _ = await add_upload(db_session, mem, fx, sd.make_w2())
    fx.engagement.status = EngagementStatus.COMPLETE
    await stages(db_session, fx, upload, mem, "classify", "assemble", "extract", "validate")
    assert (await get_engagement(db_session, fx.firm_id, fx.engagement.id)).status == \
        EngagementStatus.COMPLETE


# --- orchestration -------------------------------------------------------------------


def test_after_hooks_enqueue_the_next_stage(enqueued):
    firm, upload = uuid.uuid4(), uuid.uuid4()
    pipeline.after_ingest(firm, upload)
    pipeline.after_classify(firm, upload)
    pipeline.after_assemble(firm, upload)
    pipeline.after_extract(firm, upload)
    pipeline.after_manual_reclassify(firm, upload)
    pipeline.enqueue_extract_document(firm, upload)
    assert [job.func for job in enqueued] == [
        classify.classify_job, assemble.assemble_job, extract.extract_job,
        validate.validate_job, assemble.assemble_job, extract.extract_document_job,
    ]
    assert all(job.args == (str(firm), str(upload)) for job in enqueued)


@pytest.mark.parametrize(
    ("module", "job", "next_job"),
    [
        (classify, "classify_job", assemble.assemble_job),
        (assemble, "assemble_job", extract.extract_job),
        (extract, "extract_job", validate.validate_job),
    ],
)
def test_job_entrypoints_chain(monkeypatch, enqueued, module, job, next_job):
    monkeypatch.setattr(module, "run_in_session", lambda work: True)
    getattr(module, job)(str(uuid.uuid4()), str(uuid.uuid4()))
    assert [j.func for j in enqueued] == [next_job]


def test_job_entrypoint_stops_when_upload_missing(monkeypatch, enqueued):
    monkeypatch.setattr(classify, "run_in_session", lambda work: False)
    classify.classify_job(str(uuid.uuid4()), str(uuid.uuid4()))
    assert enqueued == []


async def test_full_inline_pipeline(db_session, fx, mem, enqueued):
    pdf = sd.combine_pdfs(sd.make_w2(), sd.make_1099_int(), sd.make_1099_b(),
                          sd.make_blank_page())
    upload, pages = await add_upload(db_session, mem, fx, pdf)
    assert await run_pipeline_inline(db_session, fx.firm_id, upload.id, mem, LLM)
    assert enqueued == []  # inline never touches the queue

    docs = await docs_of(db_session, fx)
    assert [d.doc_type for d in docs] == [DocType.FORM_1099_B, DocType.FORM_1099_INT,
                                          DocType.W2]
    assert all(d.status == DocumentStatus.EXTRACTED for d in docs)
    b = docs[0]
    assert b.page_ids == [str(pages[2].id), str(pages[3].id)]
    assert pages[4].doc_type == DocType.BLANK
    assert str(pages[4].id) not in {pid for d in docs for pid in d.page_ids}
    for doc in docs:
        fields = await fields_of(db_session, fx, doc)
        expected = {k for k, v in sd.default_values(doc.doc_type).items() if v is not None}
        assert set(fields) == expected
    assert await flags_of(db_session, fx) == []  # the synthetic defaults are consistent
    assert fx.engagement.status == EngagementStatus.REVIEW
    audit = [a for a in await list_audit_log(db_session, fx.firm_id)
             if a.entity_type == "engagement"]
    assert [(a.user_id, a.after["status"]) for a in audit] == [(None, "review")]
    calls = await list_llm_calls(db_session, fx.firm_id)
    assert sorted(c.purpose for c in calls).count("classify") == 5
    assert sorted(c.purpose for c in calls).count("extract") == 3
    assert all(c.engagement_id == fx.engagement.id for c in calls)

    assert await run_pipeline_inline(db_session, fx.firm_id, upload.id, mem, LLM)
    assert {d.id for d in await docs_of(db_session, fx)} == {d.id for d in docs}
    assert len(await list_llm_calls(db_session, fx.firm_id)) == len(calls)


async def test_extract_stores_model_bbox_only(db_session, fx, mem):
    from app.services.llm import ExtractedField, ExtractionResult

    class Boxed(FakeLLMClient):
        async def extract_fields(self, *a, **k):
            result = await super().extract_fields(*a, **k)
            fields = dict(result.fields)
            fields["wages"] = ExtractedField("wages", "present", "52,345.67", 0.9, 0,
                                             {"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.04})
            return ExtractionResult(fields, result.payer_name, result.tax_year)

    upload, [page] = await add_upload(db_session, mem, fx, sd.make_w2())
    await stages(db_session, fx, upload, mem, "classify", "assemble")
    await run_extract(db_session, fx.firm_id, upload.id, mem, Boxed())
    [doc] = await docs_of(db_session, fx)
    fields = await fields_of(db_session, fx, doc)
    assert fields["wages"].bbox_norm == {"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.04}
    assert fields["wages"].source_page_id == page.id
    assert fields["payer_name"].bbox_norm is None  # the fake never invents boxes
