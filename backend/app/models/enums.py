import enum
from collections.abc import Sequence

from sqlalchemy import Enum as PgEnum


class UserRole(enum.StrEnum):
    ADMIN = "admin"
    PREPARER = "preparer"


class EngagementStatus(enum.StrEnum):
    INTAKE = "intake"
    PROCESSING = "processing"
    REVIEW = "review"
    COMPLETE = "complete"


class UploadedBy(enum.StrEnum):
    USER = "user"
    CLIENT_LINK = "client_link"


class UploadStatus(enum.StrEnum):
    RECEIVED = "received"
    PROCESSING = "processing"
    PROCESSED = "processed"
    NEEDS_PASSWORD = "needs_password"  # noqa: S105  not a credential, an upload state
    FAILED = "failed"


class DocumentStatus(enum.StrEnum):
    CLASSIFIED = "classified"
    EXTRACTED = "extracted"
    VERIFIED = "verified"
    REJECTED = "rejected"


class ExpectedDocumentSource(enum.StrEnum):
    PRIOR_YEAR = "prior_year"
    MANUAL = "manual"


class ExpectedDocumentStatus(enum.StrEnum):
    EXPECTED = "expected"
    RECEIVED = "received"
    WAIVED = "waived"


class FlagSeverity(enum.StrEnum):
    INFO = "info"
    WARN = "warn"
    ERROR = "error"


class DocType(enum.StrEnum):
    W2 = "W2"
    FORM_1099_INT = "1099-INT"
    FORM_1099_DIV = "1099-DIV"
    FORM_1099_B = "1099-B"
    FORM_1099_R = "1099-R"
    FORM_1099_NEC = "1099-NEC"
    FORM_1099_MISC = "1099-MISC"
    FORM_1099_G = "1099-G"
    FORM_1099_K = "1099-K"
    SSA_1099 = "SSA-1099"
    FORM_1098 = "1098"
    FORM_1098_T = "1098-T"
    FORM_1098_E = "1098-E"
    K1_FACE = "K1-FACE"
    BROKERAGE_PACKET = "BROKERAGE-PACKET"
    PROPERTY_TAX = "PROPERTY-TAX"
    CHARITABLE_RECEIPT = "CHARITABLE-RECEIPT"
    PRIOR_YEAR_RETURN = "PRIOR-YEAR-RETURN"
    ID_DOCUMENT = "ID-DOCUMENT"
    OTHER = "OTHER"
    BLANK = "BLANK"


def pg_enum(enum_cls: type[enum.Enum], name: str) -> PgEnum:
    def _values(obj: type[enum.Enum]) -> Sequence[str]:
        return [member.value for member in obj]

    return PgEnum(enum_cls, name=name, values_callable=_values)


# Native Postgres ENUM types are created once per name; a column type shared by
# several tables (e.g. doc_type) must reuse the same instance, not call pg_enum()
# again, or Alembic/DDL emission will try to create the type more than once.
USER_ROLE_ENUM = pg_enum(UserRole, "user_role")
ENGAGEMENT_STATUS_ENUM = pg_enum(EngagementStatus, "engagement_status")
UPLOADED_BY_ENUM = pg_enum(UploadedBy, "uploaded_by")
UPLOAD_STATUS_ENUM = pg_enum(UploadStatus, "upload_status")
DOCUMENT_STATUS_ENUM = pg_enum(DocumentStatus, "document_status")
EXPECTED_DOCUMENT_SOURCE_ENUM = pg_enum(ExpectedDocumentSource, "expected_document_source")
EXPECTED_DOCUMENT_STATUS_ENUM = pg_enum(ExpectedDocumentStatus, "expected_document_status")
FLAG_SEVERITY_ENUM = pg_enum(FlagSeverity, "flag_severity")
DOC_TYPE_ENUM = pg_enum(DocType, "doc_type")


class PageStatus(enum.StrEnum):
    """Stored as a plain string column (pages.status is untyped in the spec), but
    only these values are ever written."""

    PENDING = "pending"  # row created, image not rendered yet
    READY = "ready"  # image + text layer stored, awaiting classification
    CLASSIFIED = "classified"
    FAILED = "failed"
