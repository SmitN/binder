"""Shared types for doc-type schemas.

Key conventions shared by every schema so validation can reason across types:
  * ``payer_name`` / ``payer_tin``: the entity that issued the form (employer, payer,
    filer, lender), whatever the IRS calls it on that form.
  * ``recipient_tin``: our client's TIN (employee, recipient, payee, borrower, student).
  * ``federal_withholding``: federal income tax withheld.
"""

from dataclasses import dataclass, field
from typing import Literal

from app.models.enums import DocType

FieldKind = Literal[
    "money", "ssn", "ein", "tin", "text", "year", "date", "code", "state", "bool", "percent"
]

TIN_KINDS: frozenset[FieldKind] = frozenset({"ssn", "ein", "tin"})


@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    box: str  # IRS box number/letter as printed; "" when the item has no box
    kind: FieldKind
    required: bool = False
    # Gain/loss style amounts may legitimately be negative.
    allow_negative: bool = False


@dataclass(frozen=True)
class DocTypeSchema:
    doc_type: DocType
    title: str  # human-readable form name, e.g. "Form W-2"
    fields: tuple[FieldSpec, ...] = field(default_factory=tuple)

    def keys(self) -> tuple[str, ...]:
        return tuple(f.key for f in self.fields)

    def get(self, key: str) -> FieldSpec | None:
        return next((f for f in self.fields if f.key == key), None)

    def has(self, key: str) -> bool:
        return self.get(key) is not None


def money(key: str, box: str, label: str, *, required: bool = False,
          allow_negative: bool = False) -> FieldSpec:
    return FieldSpec(key, label, box, "money", required, allow_negative)


def withholding(box: str) -> FieldSpec:
    return money("federal_withholding", box, "Federal income tax withheld")
