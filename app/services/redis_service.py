import os
import redis
from dotenv import load_dotenv

load_dotenv()

REDIS_URL = os.getenv("REDIS_URL")

if not REDIS_URL:
    raise RuntimeError("REDIS_URL is not configured")

QUEUE_NAME = "scan_jobs"


def get_redis_client():
    return redis.Redis.from_url(
        REDIS_URL,
        decode_responses=True,
        socket_connect_timeout=5,
        socket_timeout=15,
    )


def enqueue_scan(scan_id: str, object_name: str):
    client = get_redis_client()

    try:
        job = {
            "scan_id": scan_id,
            "object_name": object_name,
        }

        client.xadd(QUEUE_NAME, job)

    except redis.RedisError as exc:
        raise RuntimeError(f"Cannot enqueue scan: {exc}") from exc

    finally:
        client.close()