from redis.asyncio import Redis

from app.config import get_settings


def make_redis(redis_url: str) -> Redis:
    return Redis.from_url(redis_url)


redis_client = make_redis(get_settings().redis_url)


async def check_redis_connection(client: Redis = redis_client) -> bool:
    try:
        return bool(await client.ping())
    except Exception:
        return False
