"""Per-account login throttling (security review M3).

After MAX_FAILURES wrong passwords for one email within WINDOW_SECONDS, further
attempts for that email get 429 until the window lapses; a successful login clears
the count. Counted per email, not per IP: behind the Next.js proxy every request
arrives from the same address, and a forwarded-for header would be spoofable.
The tradeoff is that someone who knows an email can hold that account in a
15-minute lockout; that is the accepted cost of stopping password guessing.

Keys hold a hash of the email, never the email itself. If Redis is unreachable
the check fails open (login still works, argon2 still slows guessing) and logs
only that it happened.
"""

import hashlib
import logging

from redis.asyncio import Redis

from app.config import get_settings

logger = logging.getLogger(__name__)

MAX_FAILURES = 10
WINDOW_SECONDS = 15 * 60
KEY_PREFIX = "login:fail:"  # tests swap this per test so runs never share counts


def _key(email: str) -> str:
    digest = hashlib.sha256(email.encode()).hexdigest()[:32]
    return f"{KEY_PREFIX}{digest}"


def _client() -> Redis:
    # A client per call: the API's async Redis client is bound to one event loop.
    return Redis.from_url(get_settings().redis_url)


async def seconds_locked(email: str) -> int:
    """0 if the email may try to log in, else seconds until it may."""
    client = _client()
    try:
        failures = await client.get(_key(email))
        if failures is None or int(failures) < MAX_FAILURES:
            return 0
        ttl = await client.ttl(_key(email))
        return max(int(ttl), 1)
    except Exception:
        logger.warning("login throttle unavailable; failing open")
        return 0
    finally:
        await client.aclose()


async def record_failure(email: str) -> None:
    client = _client()
    try:
        key = _key(email)
        async with client.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, WINDOW_SECONDS, nx=True)
            await pipe.execute()
    except Exception:
        logger.warning("login throttle unavailable; failure not counted")
    finally:
        await client.aclose()


async def clear(email: str) -> None:
    client = _client()
    try:
        await client.delete(_key(email))
    except Exception:
        logger.warning("login throttle unavailable; count not cleared")
    finally:
        await client.aclose()
