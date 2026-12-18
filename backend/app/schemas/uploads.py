from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, SecretStr

from app.models.enums import UploadStatus


class UploadOut(BaseModel):
    id: UUID
    engagement_id: UUID
    original_filename: str
    mime: str
    status: UploadStatus
    page_count: int
    created_at: datetime | None = None


MAX_PASSWORD_LENGTH = 1024


class UnlockRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    # SecretStr keeps the password out of reprs and tracebacks. No length
    # constraint here on purpose: FastAPI's 422 body echoes the failing input, so
    # the route checks length itself with a generic message.
    password: SecretStr
