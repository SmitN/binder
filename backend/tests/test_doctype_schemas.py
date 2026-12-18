import pytest
from app.models.enums import DocType
from app.schemas.doctypes import TIN_KINDS, all_schemas, get_schema

MVP_TYPES = {
    DocType.W2, DocType.FORM_1099_INT, DocType.FORM_1099_DIV, DocType.FORM_1099_NEC,
    DocType.FORM_1099_MISC, DocType.FORM_1099_R, DocType.FORM_1099_G, DocType.FORM_1099_K,
    DocType.SSA_1099, DocType.FORM_1098, DocType.FORM_1098_T, DocType.FORM_1098_E,
    DocType.FORM_1099_B,
}


def test_registry_covers_exactly_the_mvp_types():
    assert {s.doc_type for s in all_schemas()} == MVP_TYPES
    for doc_type in DocType:
        assert (get_schema(doc_type) is not None) == (doc_type in MVP_TYPES)


def test_get_schema_accepts_strings_and_rejects_unknown():
    assert get_schema("W2") is get_schema(DocType.W2)
    assert get_schema("NOPE") is None


@pytest.mark.parametrize("schema", all_schemas(), ids=lambda s: s.doc_type.value)
def test_keys_and_labels_unique(schema):
    keys = schema.keys()
    assert len(keys) == len(set(keys))
    labels = [f.label.lower() for f in schema.fields]
    assert len(labels) == len(set(labels))


@pytest.mark.parametrize("schema", all_schemas(), ids=lambda s: s.doc_type.value)
def test_shared_role_keys(schema):
    tin = schema.get("recipient_tin")
    assert tin is not None and tin.required and tin.kind in TIN_KINDS
    if schema.doc_type != DocType.SSA_1099:
        assert schema.get("payer_name") is not None
        payer_tin = schema.get("payer_tin")
        assert payer_tin is not None and payer_tin.kind in TIN_KINDS
    # 1099-MISC and 1099-G have several income boxes, none of which is always filled.
    if schema.doc_type not in {DocType.FORM_1099_MISC, DocType.FORM_1099_G}:
        assert any(f.kind == "money" and f.required for f in schema.fields)


def test_w2_box_numbers():
    w2 = get_schema(DocType.W2)
    assert w2 is not None
    boxes = {f.key: f.box for f in w2.fields}
    assert boxes["wages"] == "1"
    assert boxes["ss_tax"] == "4"
    assert boxes["medicare_tax"] == "6"
    assert boxes["payer_tin"] == "b"
