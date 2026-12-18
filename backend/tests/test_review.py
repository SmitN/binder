"""Documents + fields review routes."""

import uuid
from datetime import UTC, datetime

import pytest
from app.models.enums import DocType, DocumentStatus, EngagementStatus, FlagSeverity
from app.repos.audit_log import list_audit_log
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import AuthedUser
from tests.review_support import W2_FIELDS, add_document, add_flag, make_engagement


def _audit(entries, action: str, entity_id: uuid.UUID):
    return [e for e in entries if e.action == action and e.entity_id == entity_id]


# --- list / detail ---------------------------------------------------------------


async def test_list_documents_with_summary_counts(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    fields = dict(W2_FIELDS, wages=("50000.00", 0.4))
    doc, rows = await add_document(db_session, None, eng, fields=fields)
    rows[0].verified_by = admin.user_id
    rows[0].verified_at = datetime.now(UTC)
    await add_document(db_session, None, eng, doc_type=DocType.FORM_1099_INT, payer_name="Bank")
    await db_session.flush()

    resp = await client.get(f"/api/engagements/{eng.engagement.id}/documents", headers=admin.headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [d["doc_type"] for d in body] == ["W2", "1099-INT"]
    w2 = body[0]
    assert w2["id"] == str(doc.id)
    assert w2["field_count"] == len(W2_FIELDS)
    assert w2["fields_verified"] == 1
    assert w2["low_confidence_count"] == 1
    assert w2["page_ids"] == doc.page_ids


async def test_document_detail_orders_fields_by_schema_and_lists_missing(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    # Insert in reverse schema order to prove ordering comes from the schema.
    fields = dict(reversed(list(W2_FIELDS.items())))
    doc, _ = await add_document(db_session, None, eng, fields=fields)

    resp = await client.get(f"/api/documents/{doc.id}", headers=admin.headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    keys = [f["field_key"] for f in body["fields"]]
    assert keys == list(W2_FIELDS)
    wages = next(f for f in body["fields"] if f["field_key"] == "wages")
    assert wages["label"] == "Wages, tips, other compensation"
    assert wages["kind"] == "money"
    assert wages["box"] == "1"
    assert wages["effective_value"] == "50000.00"
    missing = {m["key"] for m in body["missing_fields"]}
    assert "medicare_wages" in missing and "wages" not in missing
    payer = next(m for m in body["missing_fields"] if m["key"] == "payer_name")
    assert payer["required"] is True


async def test_missing_fields_empty_before_extraction(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    doc, _ = await add_document(db_session, None, eng, status=DocumentStatus.CLASSIFIED)
    resp = await client.get(f"/api/documents/{doc.id}", headers=admin.headers)
    assert resp.json()["missing_fields"] == []


async def test_document_routes_require_auth(client: AsyncClient) -> None:
    resp = await client.get(f"/api/documents/{uuid.uuid4()}")
    assert resp.status_code == 401


# --- PATCH document ----------------------------------------------------------------


async def test_reject_document(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    doc, _ = await add_document(db_session, None, eng, fields=W2_FIELDS)
    resp = await client.patch(
        f"/api/documents/{doc.id}", json={"status": "rejected"}, headers=admin.headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "rejected"
    entries = _audit(await list_audit_log(db_session, admin.firm_id), "reject_document", doc.id)
    assert len(entries) == 1
    assert entries[0].before["status"] == "extracted"
    assert entries[0].after["status"] == "rejected"
    assert entries[0].user_id == admin.user_id


async def test_rename_payer_keeps_fields(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser, enqueued
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    doc, _ = await add_document(db_session, None, eng, fields=W2_FIELDS)
    resp = await client.patch(
        f"/api/documents/{doc.id}", json={"payer_name": "Acme Holdings"}, headers=admin.headers
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["payer_name"] == "Acme Holdings"
    assert body["field_count"] == len(W2_FIELDS)
    assert enqueued == []
    entries = _audit(await list_audit_log(db_session, admin.firm_id), "update_document", doc.id)
    assert entries[0].after["payer_name"] == "Acme Holdings"


async def test_change_doc_type_drops_fields_and_reenqueues_extract(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser, enqueued
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    doc, rows = await add_document(db_session, None, eng, fields=W2_FIELDS)
    stale = await add_flag(db_session, eng, related=[rows[0]])
    stale_id = stale.id
    resp = await client.patch(
        f"/api/documents/{doc.id}",
        json={"doc_type": "1099-NEC", "payer_name": "Gig Co"},
        headers=admin.headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["doc_type"] == "1099-NEC"
    assert body["payer_name"] == "Gig Co"
    assert body["status"] == "classified"
    assert body["fields"] == []
    assert len(enqueued) == 1
    assert enqueued[0].func.__name__ == "extract_document_job"
    assert str(doc.id) in enqueued[0].args
    flags = await client.get(
        f"/api/engagements/{eng.engagement.id}/flags?include_resolved=true", headers=admin.headers
    )
    assert str(stale_id) not in {f["id"] for f in flags.json()}
    entries = _audit(await list_audit_log(db_session, admin.firm_id), "change_doc_type", doc.id)
    assert entries[0].before["doc_type"] == "W2"
    assert entries[0].after["doc_type"] == "1099-NEC"


async def test_change_doc_type_keeps_resolved_flags_and_pins_pages(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    doc, rows = await add_document(db_session, None, eng, fields=W2_FIELDS, pages=2)
    resolved = await add_flag(db_session, eng, related=[rows[0]], resolved_by=admin.user_id)
    resolved_id = resolved.id
    resp = await client.patch(
        f"/api/documents/{doc.id}", json={"doc_type": "1099-NEC"}, headers=admin.headers
    )
    assert resp.status_code == 200, resp.text
    flags = await client.get(
        f"/api/engagements/{eng.engagement.id}/flags?include_resolved=true", headers=admin.headers
    )
    kept = next(f for f in flags.json() if f["id"] == str(resolved_id))
    assert kept["resolved_by"] == str(admin.user_id)
    assert kept["related_field_ids"] == []
    pages = await client.get(f"/api/engagements/{eng.engagement.id}/pages", headers=admin.headers)
    pinned = [p for p in pages.json() if p["id"] in doc.page_ids]
    assert len(pinned) == 2
    assert all(p["doc_type"] == "1099-NEC" and p["classify_confidence"] == 1.0 for p in pinned)


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"status": "verified"},
        {"status": "rejected", "doc_type": "W2"},
        {"doc_type": "NOT-A-TYPE"},
        {"payer_name": "x", "firm_id": str(uuid.uuid4())},
    ],
)
async def test_patch_document_validation(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser, body
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    doc, _ = await add_document(db_session, None, eng)
    resp = await client.patch(f"/api/documents/{doc.id}", json=body, headers=admin.headers)
    assert resp.status_code == 422


async def test_completed_engagement_is_read_only(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id, status=EngagementStatus.COMPLETE)
    doc, rows = await add_document(db_session, None, eng, fields=W2_FIELDS)
    h = admin.headers
    assert (await client.patch(f"/api/documents/{doc.id}", json={"status": "rejected"}, headers=h)).status_code == 409
    assert (await client.post(f"/api/documents/{doc.id}/verify", headers=h)).status_code == 409
    assert (
        await client.patch(f"/api/fields/{rows[0].id}", json={"action": "verify"}, headers=h)
    ).status_code == 409
    # Reading stays allowed.
    assert (await client.get(f"/api/documents/{doc.id}", headers=h)).status_code == 200


# --- verify-all -----------------------------------------------------------------


async def test_verify_all_marks_fields_and_document(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    doc, rows = await add_document(db_session, None, eng, fields=W2_FIELDS)
    resp = await client.post(f"/api/documents/{doc.id}/verify", headers=admin.headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "verified"
    assert body["fields_verified"] == len(W2_FIELDS)
    assert all(f["verified_by"] == str(admin.user_id) for f in body["fields"])
    assert all(f["verified_at"] for f in body["fields"])
    assert all(f["corrected_value"] is None for f in body["fields"])
    log = await list_audit_log(db_session, admin.firm_id)
    assert len(_audit(log, "verify_document", doc.id)) == 1
    assert len([e for e in log if e.action == "verify_field"]) == len(W2_FIELDS)


async def test_verify_all_refuses_unreadable_field_until_corrected(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    doc, rows = await add_document(
        db_session, None, eng, fields=dict(W2_FIELDS, ss_tax=("", 0.0))
    )
    unreadable = next(r for r in rows if r.field_key == "ss_tax")
    resp = await client.post(f"/api/documents/{doc.id}/verify", headers=admin.headers)
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert "1 field(s)" in detail["message"]
    assert detail["field_ids"] == [str(unreadable.id)]
    await db_session.refresh(doc)
    assert doc.status == DocumentStatus.EXTRACTED

    # A plain verify of an unreadable field is refused too; a correction is what's needed.
    resp = await client.patch(
        f"/api/fields/{unreadable.id}", json={"action": "verify"}, headers=admin.headers
    )
    assert resp.status_code == 409
    resp = await client.patch(
        f"/api/fields/{unreadable.id}",
        json={"action": "correct", "corrected_value": "3100.00"},
        headers=admin.headers,
    )
    assert resp.status_code == 200
    resp = await client.post(f"/api/documents/{doc.id}/verify", headers=admin.headers)
    assert resp.status_code == 200, resp.text


async def test_verify_all_refuses_low_confidence_and_flagged_fields(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    doc, rows = await add_document(
        db_session, None, eng, fields=dict(W2_FIELDS, wages=("50000.00", 0.5))
    )
    flagged = next(r for r in rows if r.field_key == "ss_tax")
    await add_flag(db_session, eng, related=[flagged])
    # A resolved flag doesn't block.
    await add_flag(
        db_session, eng, related=[rows[0]], resolved_by=admin.user_id, rule_key="other"
    )
    resp = await client.post(f"/api/documents/{doc.id}/verify", headers=admin.headers)
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert "2 field(s) still need individual review" in detail["message"]
    low = next(r for r in rows if r.field_key == "wages")
    assert set(detail["field_ids"]) == {str(low.id), str(flagged.id)}

    for row in (low, flagged):
        resp = await client.patch(
            f"/api/fields/{row.id}", json={"action": "verify"}, headers=admin.headers
        )
        assert resp.status_code == 200
    resp = await client.post(f"/api/documents/{doc.id}/verify", headers=admin.headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "verified"


async def test_verify_all_refuses_rejected_and_unextracted(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    rejected, _ = await add_document(db_session, None, eng, status=DocumentStatus.REJECTED)
    pending, _ = await add_document(db_session, None, eng, status=DocumentStatus.CLASSIFIED)
    for doc in (rejected, pending):
        resp = await client.post(f"/api/documents/{doc.id}/verify", headers=admin.headers)
        assert resp.status_code == 409


async def test_verify_all_keeps_earlier_verifications(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    doc, rows = await add_document(db_session, None, eng, fields=W2_FIELDS)
    first = await client.patch(
        f"/api/fields/{rows[0].id}", json={"action": "verify"}, headers=admin.headers
    )
    stamped = first.json()["verified_at"]
    resp = await client.post(f"/api/documents/{doc.id}/verify", headers=admin.headers)
    field = next(f for f in resp.json()["fields"] if f["id"] == str(rows[0].id))
    assert field["verified_at"] == stamped


# --- field verify / correct / unverify ----------------------------------------


async def test_field_verify_correct_unverify_transitions(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    doc, rows = await add_document(
        db_session, None, eng, fields={"wages": ("50000.00", 0.9), "ss_tax": ("3100.00", 0.9)}
    )
    wages, ss_tax = rows

    resp = await client.patch(f"/api/fields/{wages.id}", json={"action": "verify"}, headers=admin.headers)
    assert resp.status_code == 200, resp.text
    out = resp.json()
    assert out["verified_by"] == str(admin.user_id)
    assert out["verified_at"] is not None
    assert out["label"] == "Wages, tips, other compensation"
    await db_session.refresh(doc)
    assert doc.status == DocumentStatus.EXTRACTED  # one field still unverified

    resp = await client.patch(
        f"/api/fields/{ss_tax.id}",
        json={"action": "correct", "corrected_value": " 3,100.50 "},
        headers=admin.headers,
    )
    assert resp.status_code == 200, resp.text
    out = resp.json()
    assert out["corrected_value"] == "3,100.50"
    assert out["effective_value"] == "3,100.50"
    assert out["value_raw"] == "3100.00"  # the AI's original stays visible
    assert out["verified_by"] == str(admin.user_id)
    await db_session.refresh(doc)
    assert doc.status == DocumentStatus.VERIFIED

    resp = await client.patch(f"/api/fields/{ss_tax.id}", json={"action": "unverify"}, headers=admin.headers)
    assert resp.status_code == 200
    out = resp.json()
    assert out["verified_by"] is None and out["verified_at"] is None
    assert out["corrected_value"] == "3,100.50"
    await db_session.refresh(doc)
    assert doc.status == DocumentStatus.EXTRACTED

    log = await list_audit_log(db_session, admin.firm_id)
    correct = _audit(log, "correct_field", ss_tax.id)[0]
    assert correct.before["corrected_value"] is None
    assert correct.after["corrected_value"] == "3,100.50"
    assert correct.after["verified_by"] == str(admin.user_id)
    unverify = _audit(log, "unverify_field", ss_tax.id)[0]
    assert unverify.after["verified_at"] is None
    assert len(_audit(log, "verify_field", wages.id)) == 1


async def test_correct_with_empty_string_confirms_blank(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    doc, rows = await add_document(db_session, None, eng, fields={"wages": ("", 0.0)})
    resp = await client.patch(
        f"/api/fields/{rows[0].id}",
        json={"action": "correct", "corrected_value": ""},
        headers=admin.headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["corrected_value"] == ""
    assert resp.json()["effective_value"] == ""
    await db_session.refresh(doc)
    assert doc.status == DocumentStatus.VERIFIED


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"action": "approve"},
        {"action": "correct"},
        {"action": "verify", "corrected_value": "1"},
        {"action": "unverify", "corrected_value": "1"},
        {"action": "verify", "verified_by": str(uuid.uuid4())},
    ],
)
async def test_patch_field_validation(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser, body
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    _, rows = await add_document(db_session, None, eng, fields=W2_FIELDS)
    resp = await client.patch(f"/api/fields/{rows[0].id}", json=body, headers=admin.headers)
    assert resp.status_code == 422


async def test_patch_field_on_rejected_document_is_409(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    _, rows = await add_document(
        db_session, None, eng, fields=W2_FIELDS, status=DocumentStatus.REJECTED
    )
    resp = await client.patch(f"/api/fields/{rows[0].id}", json={"action": "verify"}, headers=admin.headers)
    assert resp.status_code == 409


# --- cross-firm: every route 404s ----------------------------------------------


async def test_cross_firm_document_and_field_routes_404(
    client: AsyncClient,
    db_session: AsyncSession,
    admin: AuthedUser,
    other_firm_admin: AuthedUser,
    enqueued,
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    doc, rows = await add_document(db_session, None, eng, fields=W2_FIELDS)
    await add_flag(db_session, eng, severity=FlagSeverity.WARN)
    h = other_firm_admin.headers
    calls = [
        client.get(f"/api/engagements/{eng.engagement.id}/documents", headers=h),
        client.get(f"/api/documents/{doc.id}", headers=h),
        client.patch(f"/api/documents/{doc.id}", json={"status": "rejected"}, headers=h),
        client.patch(f"/api/documents/{doc.id}", json={"doc_type": "1099-NEC"}, headers=h),
        client.post(f"/api/documents/{doc.id}/verify", headers=h),
        client.patch(f"/api/fields/{rows[0].id}", json={"action": "verify"}, headers=h),
        client.patch(
            f"/api/fields/{rows[0].id}", json={"action": "correct", "corrected_value": "1"}, headers=h
        ),
        client.patch(f"/api/fields/{rows[0].id}", json={"action": "unverify"}, headers=h),
    ]
    for call in calls:
        resp = await call
        assert resp.status_code == 404, resp.request.url
    await db_session.refresh(doc)
    assert doc.status == DocumentStatus.EXTRACTED
    assert enqueued == []


async def test_field_correction_reruns_validation(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    eng = await make_engagement(db_session, admin.firm_id)
    _, rows = await add_document(
        db_session, None, eng, fields=dict(W2_FIELDS, ss_tax=("1000.00", 0.95))
    )
    by_key = {r.field_key: r for r in rows}
    flags_url = f"/api/engagements/{eng.engagement.id}/flags"

    await client.patch(f"/api/fields/{by_key['wages'].id}", json={"action": "verify"}, headers=admin.headers)
    flags = (await client.get(flags_url, headers=admin.headers)).json()
    ratio = [f for f in flags if f["rule_key"] == "w2_ss_tax_ratio"]
    assert len(ratio) == 1
    assert str(by_key["ss_tax"].id) in ratio[0]["related_field_ids"]
    assert "1000" not in ratio[0]["message"]  # no values in flag messages

    resp = await client.patch(
        f"/api/fields/{by_key['ss_tax'].id}",
        json={"action": "correct", "corrected_value": "3100.00"},
        headers=admin.headers,
    )
    assert resp.status_code == 200
    flags = (await client.get(flags_url, headers=admin.headers)).json()
    assert not [f for f in flags if f["rule_key"] == "w2_ss_tax_ratio"]


async def test_flags_carry_their_document_id(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    from app.jobs.validate import revalidate_engagement

    eng = await make_engagement(db_session, admin.firm_id)
    # Box 4 far from 6.2% of Box 3: a field-level flag on this document.
    fields = dict(W2_FIELDS, ss_tax=("9.00", 0.95))
    doc, _ = await add_document(db_session, None, eng, fields=fields)
    await revalidate_engagement(db_session, admin.firm_id, eng.engagement.id)
    await db_session.flush()
    flags = (
        await client.get(f"/api/engagements/{eng.engagement.id}/flags", headers=admin.headers)
    ).json()
    ratio = [f for f in flags if f["rule_key"] == "w2_ss_tax_ratio"]
    assert ratio and all(f["document_id"] == str(doc.id) for f in ratio)
