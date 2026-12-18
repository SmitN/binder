"""Shared plumbing for RQ jobs.

RQ calls plain sync functions; the app's data layer is async SQLAlchemy. Each job
module exposes:
  * an ``async def run_<stage>(session, firm_id, ..., storage, llm)`` implementation
    that takes all dependencies explicitly (tests call this directly with the
    transactional test session and in-memory fakes), and
  * a thin sync ``<stage>_job(firm_id: str, ...)`` entrypoint that RQ enqueues,
    which calls :func:`run_in_session` to build a fresh engine + session.

Job arguments are only ever UUID strings: never file bytes, passwords or extracted
values (RQ persists arguments in Redis).
"""

import asyncio
from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings


def run_in_session[T](work: Callable[[AsyncSession], Awaitable[T]]) -> T:
    async def _main() -> T:
        engine = create_async_engine(
            get_settings().database_url, poolclass=NullPool, hide_parameters=True
        )
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                return await work(session)
        finally:
            await engine.dispose()

    return asyncio.run(_main())
