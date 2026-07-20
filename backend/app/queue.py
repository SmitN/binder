import redis
from rq import Queue

from app.config import get_settings

_settings = get_settings()
sync_redis_conn = redis.Redis.from_url(_settings.redis_url)
default_queue = Queue("default", connection=sync_redis_conn)
