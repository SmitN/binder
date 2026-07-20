from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.repos._base import list_scoped


async def create_audit_log_entry(
    session: AsyncSession,
    firm_id: UUID,
    *,
    action: str,
    entity_type: str,
    entity_id: UUID,
    user_id: UUID | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> AuditLog:
    entry = AuditLog(
        firm_id=firm_id,
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        before=before,
        after=after,
    )
    session.add(entry)
    await session.flush()
    return entry


async def list_audit_log(session: AsyncSession, firm_id: UUID) -> Sequence[AuditLog]:
    return await list_scoped(session, AuditLog, firm_id)
