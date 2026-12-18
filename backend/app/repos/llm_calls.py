from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.llm_call import LlmCall
from app.repos._base import list_scoped


async def create_llm_call(
    session: AsyncSession,
    firm_id: UUID,
    *,
    purpose: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    latency_ms: int,
    engagement_id: UUID | None = None,
) -> LlmCall:
    call = LlmCall(
        firm_id=firm_id,
        purpose=purpose,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        latency_ms=latency_ms,
        engagement_id=engagement_id,
    )
    session.add(call)
    await session.flush()
    return call


async def list_llm_calls(session: AsyncSession, firm_id: UUID) -> Sequence[LlmCall]:
    return await list_scoped(session, LlmCall, firm_id)
