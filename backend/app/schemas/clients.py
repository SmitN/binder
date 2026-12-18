from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

DisplayName = Annotated[str, Field(min_length=1, max_length=200)]
ExternalRef = Annotated[str, Field(max_length=100)]
SsnLast4 = Annotated[str, Field(pattern=r"^\d{4}$")]


class ClientCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    display_name: DisplayName
    external_ref: ExternalRef | None = None
    ssn_last4: SsnLast4 | None = None


class ClientUpdate(BaseModel):
    """Partial update: only fields present in the body change. external_ref and
    ssn_last4 may be set to null to clear them; display_name may not."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    display_name: DisplayName | None = None
    external_ref: ExternalRef | None = None
    ssn_last4: SsnLast4 | None = None


class ClientOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    display_name: str
    external_ref: str | None
    ssn_last4: str | None
