from typing import Any

import redis
from rq import Queue

from app.config import get_settings

_settings = get_settings()
sync_redis_conn = redis.Redis.from_url(_settings.redis_url)
default_queue = Queue("default", connection=sync_redis_conn)


def enqueue(func: Any, *args: str) -> None:
    """The one way to schedule background work. Arguments must be UUID strings
    (never bytes, passwords or extracted values: RQ stores them in Redis).

    Call it as ``app.queue.enqueue(...)`` / ``queue.enqueue(...)`` through the module,
    not via ``from app.queue import enqueue``, so tests can swap it (see the
    ``enqueued`` fixture in tests/conftest.py)."""
    default_queue.enqueue(func, *args, job_timeout=900)
