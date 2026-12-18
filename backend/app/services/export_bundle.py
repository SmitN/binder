"""Everything an export needs, loaded once from the DB into plain dataclasses so the
binder/workpaper renderers are pure (and run off the event loop)."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document import Document
from app.models.engagement import Engagement
from app.models.enums import DocType, DocumentStatus, ExpectedDocumentStatus, FlagSeverity
from app.models.expected_document import ExpectedDocument
from app.models.field import Field
from app.models.flag import Flag
from app.repos.clients import get_client
from app.repos.documents import list_documents_by_engagement
from app.repos.expected_documents import list_expected_documents_by_engagement
from app.repos.fields import list_fields_for_documents
from app.repos.firms import get_firm
from app.repos.flags import list_flags_by_engagement
from app.repos.pages import get_page
from app.repos.users import list_users
from app.services.review import (
    FieldSpecLike,
    effective_value,
    is_final,
    is_open,
    is_verified,
    order_fields,
    schema_fields,
)

_DOC_TYPE_ORDER = {doc_type: index for index, doc_type in enumerate(DocType)}
_SEVERITY_ORDER = {FlagSeverity.ERROR: 0, FlagSeverity.WARN: 1, FlagSeverity.INFO: 2}


@dataclass(frozen=True)
class ColumnSpec:
    key: str
    label: str
    box: str | None
    kind: str | None

    @property
    def title(self) -> str:
        return f"{self.label} (Box {self.box})" if self.box else self.label


@dataclass(frozen=True)
class ExportField:
    key: str
    label: str
    kind: str | None
    value: str | None
    confidence: float
    corrected: bool
    verified_by_email: str | None
    verified_at: datetime | None


@dataclass(frozen=True)
class ExportDocument:
    id: UUID
    doc_type: DocType
    payer_name: str | None
    tax_year_detected: int | None
    status: DocumentStatus
    page_image_keys: list[str | None]
    fields: list[ExportField]

    @property
    def title(self) -> str:
        return f"{self.doc_type.value} - {self.payer_name or 'Unknown payer'}"


@dataclass(frozen=True)
class ExportFlag:
    severity: FlagSeverity
    rule_key: str
    message: str
    resolved: bool
    resolution_note: str | None
    related_field_ids: list[str]


@dataclass(frozen=True)
class ExportBundle:
    firm_name: str
    client_display_name: str
    tax_year: int
    engagement_status: str
    generated_at: datetime
    final: bool
    documents: list[ExportDocument]  # non-rejected, in binder order
    rejected_count: int
    flags: list[ExportFlag]
    columns: dict[DocType, list[ColumnSpec]] = field(default_factory=dict)
    missing_expected: list[str] = field(default_factory=list)  # "1099-INT - Payer" labels
    rejected: list[str] = field(default_factory=list)  # same labels, rejected documents

    @property
    def label(self) -> str:
        return "FINAL" if self.final else "DRAFT"

    def doc_types(self) -> list[DocType]:
        return sorted({d.doc_type for d in self.documents}, key=_DOC_TYPE_ORDER.__getitem__)

    def documents_of(self, doc_type: DocType) -> list[ExportDocument]:
        return [d for d in self.documents if d.doc_type == doc_type]

    @property
    def field_count(self) -> int:
        return sum(len(d.fields) for d in self.documents)

    @property
    def fields_verified(self) -> int:
        return sum(1 for d in self.documents for f in d.fields if f.verified_at is not None)

    @property
    def documents_verified(self) -> int:
        return sum(1 for d in self.documents if d.status == DocumentStatus.VERIFIED)

    @property
    def open_flags(self) -> int:
        return sum(1 for f in self.flags if not f.resolved)

    @property
    def open_error_flags(self) -> int:
        return sum(1 for f in self.flags if not f.resolved and f.severity == FlagSeverity.ERROR)


async def load_export_bundle(
    session: AsyncSession, firm_id: UUID, engagement: Engagement
) -> ExportBundle:
    firm = await get_firm(session, firm_id)
    client = await get_client(session, firm_id, engagement.client_id)
    documents = list(await list_documents_by_engagement(session, firm_id, engagement.id))
    fields = await list_fields_for_documents(session, firm_id, [d.id for d in documents])
    flags = list(await list_flags_by_engagement(session, firm_id, engagement.id))
    expected = await list_expected_documents_by_engagement(session, firm_id, engagement.id)
    emails = {user.id: user.email for user in await list_users(session, firm_id)}

    live = sorted(
        (d for d in documents if d.status != DocumentStatus.REJECTED),
        key=lambda d: (_DOC_TYPE_ORDER[d.doc_type], d.payer_name or "", str(d.id)),
    )
    export_docs = [
        await _export_document(session, firm_id, doc, fields, emails) for doc in live
    ]
    return ExportBundle(
        firm_name=firm.name if firm is not None else "",
        client_display_name=client.display_name if client is not None else "",
        tax_year=engagement.tax_year,
        engagement_status=engagement.status.value,
        generated_at=datetime.now(UTC),
        final=is_final(documents, flags),
        documents=export_docs,
        rejected_count=len(documents) - len(live),
        flags=[_export_flag(flag) for flag in _sorted_flags(flags)],
        columns=_columns(export_docs),
        missing_expected=_missing_expected(expected, live),
        rejected=[
            f"{d.doc_type.value} - {d.payer_name or 'payer not read'}"
            for d in sorted(
                (d for d in documents if d.status == DocumentStatus.REJECTED),
                key=lambda d: (_DOC_TYPE_ORDER[d.doc_type], d.payer_name or "", str(d.id)),
            )
        ],
    )


async def _export_document(
    session: AsyncSession,
    firm_id: UUID,
    document: Document,
    all_fields: Sequence[Field],
    emails: dict[UUID, str],
) -> ExportDocument:
    specs = schema_fields(document.doc_type)
    by_key = {spec.key: spec for spec in specs}
    own = order_fields((f for f in all_fields if f.document_id == document.id), specs)
    page_keys: list[str | None] = []
    for page_id in document.page_ids:
        page = await get_page(session, firm_id, UUID(page_id))
        page_keys.append(page.s3_image_key if page is not None else None)
    return ExportDocument(
        id=document.id,
        doc_type=document.doc_type,
        payer_name=document.payer_name,
        tax_year_detected=document.tax_year_detected,
        status=document.status,
        page_image_keys=page_keys,
        fields=[_export_field(f, by_key.get(f.field_key), emails) for f in own],
    )


def _export_field(
    field_row: Field, spec: FieldSpecLike | None, emails: dict[UUID, str]
) -> ExportField:
    verified = is_verified(field_row)
    return ExportField(
        key=field_row.field_key,
        label=spec.label if spec is not None else field_row.field_key,
        kind=spec.kind if spec is not None else None,
        value=effective_value(field_row),
        confidence=field_row.confidence,
        corrected=field_row.corrected_value is not None,
        verified_by_email=emails.get(field_row.verified_by) if field_row.verified_by else None,
        verified_at=field_row.verified_at if verified else None,
    )


def _sorted_flags(flags: list[Flag]) -> list[Flag]:
    return sorted(
        flags, key=lambda f: (not is_open(f), _SEVERITY_ORDER[f.severity], f.rule_key, str(f.id))
    )


def _export_flag(flag: Flag) -> ExportFlag:
    return ExportFlag(
        severity=flag.severity,
        rule_key=flag.rule_key,
        message=flag.message,
        resolved=not is_open(flag),
        resolution_note=flag.resolution_note,
        related_field_ids=list(flag.related_field_ids or []),
    )


def _columns(documents: list[ExportDocument]) -> dict[DocType, list[ColumnSpec]]:
    """Schema columns per doc type, plus any extracted key the schema lacks."""
    columns: dict[DocType, list[ColumnSpec]] = {}
    for doc_type in {d.doc_type for d in documents}:
        specs = [
            ColumnSpec(s.key, s.label, s.box, s.kind) for s in schema_fields(doc_type)
        ]
        known = {c.key for c in specs}
        extra = sorted(
            {f.key for d in documents if d.doc_type == doc_type for f in d.fields} - known
        )
        columns[doc_type] = specs + [ColumnSpec(key, key, None, None) for key in extra]
    return columns


def _missing_expected(
    expected: Sequence[ExpectedDocument], live: Sequence[Document]
) -> list[str]:
    """Expected documents still outstanding. Also matched against the documents
    present, so the list is right even before validation marks them received."""

    def matches(row: ExpectedDocument, doc: Document) -> bool:
        if doc.doc_type != row.doc_type:
            return False
        if not row.payer_name:
            return True
        return (doc.payer_name or "").strip().casefold() == row.payer_name.strip().casefold()

    outstanding = [
        row
        for row in expected
        if row.status == ExpectedDocumentStatus.EXPECTED
        and not any(matches(row, doc) for doc in live)
    ]
    outstanding.sort(key=lambda r: (_DOC_TYPE_ORDER[r.doc_type], r.payer_name or ""))
    return [f"{r.doc_type.value} - {r.payer_name or 'any payer'}" for r in outstanding]
