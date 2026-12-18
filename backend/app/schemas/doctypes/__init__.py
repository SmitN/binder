"""Doc-type schemas: which fields extraction asks for, per doc type.

Only the MVP types have schemas; every other taxonomy member is classified but has
no fields (``get_schema`` returns ``None``)."""

from app.models.enums import DocType
from app.schemas.doctypes import (
    f1098,
    f1098_e,
    f1098_t,
    f1099_b,
    f1099_div,
    f1099_g,
    f1099_int,
    f1099_k,
    f1099_misc,
    f1099_nec,
    f1099_r,
    ssa_1099,
    w2,
)
from app.schemas.doctypes._base import TIN_KINDS, DocTypeSchema, FieldKind, FieldSpec

_REGISTRY: dict[DocType, DocTypeSchema] = {
    module.SCHEMA.doc_type: module.SCHEMA
    for module in (
        w2, f1099_int, f1099_div, f1099_nec, f1099_misc, f1099_r, f1099_g, f1099_k,
        ssa_1099, f1098, f1098_t, f1098_e, f1099_b,
    )
}


def get_schema(doc_type: DocType | str) -> DocTypeSchema | None:
    try:
        return _REGISTRY.get(DocType(doc_type))
    except ValueError:
        return None


def all_schemas() -> tuple[DocTypeSchema, ...]:
    return tuple(_REGISTRY.values())


__all__ = ["TIN_KINDS", "DocTypeSchema", "FieldKind", "FieldSpec", "all_schemas", "get_schema"]
