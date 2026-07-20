from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.enums import UserRole


class RegisterFirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    firm_name: str = Field(min_length=1, max_length=200)
    admin_email: EmailStr
    admin_password: str = Field(min_length=8, max_length=200)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105  OAuth2 token type literal, not a credential


class InviteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    role: UserRole


class InviteResponse(BaseModel):
    id: UUID
    email: str
    role: UserRole
    expires_at: datetime
    # Raw token, returned once. There's no email service yet (see CLAUDE.md stack
    # notes) so the caller (an admin, via the frontend) is responsible for relaying
    # it to the invitee out of band until that's wired up.
    token: str


class AcceptInviteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1)
    password: str = Field(min_length=8, max_length=200)
