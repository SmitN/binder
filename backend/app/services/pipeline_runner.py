"""Run the post-ingest pipeline inline, in one process, without Redis.

Used by the demo seed and end-to-end tests. Run ingest first; this does
classify -> assemble -> extract -> validate for one upload, committing after each
stage like the RQ jobs do (but never enqueuing)."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs.assemble import run_assemble
from app.jobs.classify import run_classify
from app.jobs.extract import run_extract
from app.jobs.validate import run_validate
from app.services.llm import LLMClient
from app.services.storage import Storage


async def run_pipeline_inline(
    session: AsyncSession, firm_id: UUID, upload_id: UUID, storage: Storage, llm: LLMClient
) -> bool:
    """Returns False if the upload doesn't exist."""
    for stage in (run_classify, run_assemble, run_extract, run_validate):
        if not await stage(session, firm_id, upload_id, storage, llm):
            return False
    return True
