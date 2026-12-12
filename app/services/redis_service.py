"""Redis Streams client, job submission, consumer group helpers, and health checks."""

import os
from pathlib import Path
from urllib.parse import quote
from uuid import UUID

import redis
from redis.exceptions import RedisError, ResponseError

try:
    from dotenv import load_dotenv

    _PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
    load_dotenv(_PROJECT_ROOT / ".env", override=False)
except ImportError:
    pass


QUEUE_NAME = os.getenv("SCAN_QUEUE_NAME", "scan_jobs")
GROUP_NAME = os.getenv("SCAN_CONSUMER_GROUP", "scan_workers")


class QueueOperationError(RuntimeError):
    """Raised when a Redis Stream operation or message validation fails."""


def get_redis_url() -> str:
    """Resolve the Redis connection URL from environment variables."""
    redis_url = os.getenv("REDIS_URL")
    if redis_url:
        return redis_url

    host = os.getenv("REDIS_HOST", "localhost")
    port = int(os.getenv("REDIS_PORT", "6379"))
    password = os.getenv("REDIS_PASSWORD")
    db_index = int(os.getenv("REDIS_DB", "0"))

    if password:
        encoded_password = quote(password, safe="")
        return f"redis://:{encoded_password}@{host}:{port}/{db_index}"
    return f"redis://{host}:{port}/{db_index}"


def get_redis_client(socket_timeout: float | None = 15.0) -> redis.Redis:
    """Create a configured Redis client with connection and read timeouts."""
    return redis.Redis.from_url(
        get_redis_url(),
        decode_responses=True,
        socket_connect_timeout=5.0,
        socket_timeout=socket_timeout,
    )


def _validate_job_fields(scan_id: UUID | str, object_name: str) -> dict[str, str]:
    """Build and validate the flat Redis Stream entry payload for a scan job."""
    clean_scan_id = str(scan_id).strip() if scan_id is not None else ""
    if not clean_scan_id:
        raise ValueError("scan_id must be a non-empty UUID or string")
    if not isinstance(object_name, str) or not object_name.strip():
        raise ValueError("object_name must be a non-empty MinIO object reference")

    return {
        "scan_id": clean_scan_id,
        "object_name": object_name.strip(),
    }


def enqueue_scan(
    scan_id: UUID | str,
    object_name: str,
    queue_name: str | None = None,
    client: redis.Redis | None = None,
) -> str:
    """Submit a scan job to the Redis Stream (XADD) and return its stream entry ID."""
    job = _validate_job_fields(scan_id=scan_id, object_name=object_name)
    target_queue = queue_name or QUEUE_NAME
    owns_client = client is None
    redis_client = client or get_redis_client()

    try:
        return str(redis_client.xadd(target_queue, job))
    except RedisError as exc:
        raise QueueOperationError(
            f"Cannot enqueue scan {job['scan_id']} to '{target_queue}': {exc}"
        ) from exc
    finally:
        if owns_client:
            redis_client.close()


def ensure_consumer_group(
    queue_name: str | None = None,
    group_name: str | None = None,
    client: redis.Redis | None = None,
) -> None:
    """Create the Redis Stream consumer group if it does not already exist."""
    target_queue = queue_name or QUEUE_NAME
    target_group = group_name or GROUP_NAME
    owns_client = client is None
    redis_client = client or get_redis_client()

    try:
        redis_client.xgroup_create(
            target_queue,
            target_group,
            id="0",
            mkstream=True,
        )
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise QueueOperationError(
                f"Cannot create consumer group '{target_group}' on '{target_queue}': {exc}"
            ) from exc
    except RedisError as exc:
        raise QueueOperationError(
            f"Cannot initialize consumer group '{target_group}' on '{target_queue}': {exc}"
        ) from exc
    finally:
        if owns_client:
            redis_client.close()


def consume_scan_job(
    consumer_name: str = "worker-1",
    block_ms: int = 5000,
    queue_name: str | None = None,
    group_name: str | None = None,
    client: redis.Redis | None = None,
) -> tuple[str, dict[str, str]] | None:
    """Read one pending or new scan job from the Redis Stream via XREADGROUP."""
    target_queue = queue_name or QUEUE_NAME
    target_group = group_name or GROUP_NAME
    owns_client = client is None
    socket_timeout = None if block_ms == 0 else max(15.0, (block_ms / 1000.0) + 5.0)
    redis_client = client or get_redis_client(socket_timeout=socket_timeout)

    try:
        ensure_consumer_group(
            queue_name=target_queue,
            group_name=target_group,
            client=redis_client,
        )
        messages = redis_client.xreadgroup(
            target_group,
            consumer_name,
            {target_queue: ">"},
            count=1,
            block=block_ms,
        )
    except QueueOperationError:
        raise
    except RedisError as exc:
        raise QueueOperationError(
            f"Failed to read scan job from '{target_queue}': {exc}"
        ) from exc
    finally:
        if owns_client:
            redis_client.close()

    if not messages:
        return None

    _, entries = messages[0]
    if not entries:
        return None

    message_id, data = entries[0]
    if not isinstance(data, dict) or not data.get("scan_id") or not data.get("object_name"):
        raise QueueOperationError(
            f"Malformed scan job entry {message_id!r} in '{target_queue}'"
        )
    return str(message_id), data


def ack_scan_job(
    message_id: str,
    queue_name: str | None = None,
    group_name: str | None = None,
    client: redis.Redis | None = None,
) -> int:
    """Acknowledge a processed scan job in the Redis Stream via XACK."""
    target_queue = queue_name or QUEUE_NAME
    target_group = group_name or GROUP_NAME
    owns_client = client is None
    redis_client = client or get_redis_client()

    try:
        return int(redis_client.xack(target_queue, target_group, message_id))
    except RedisError as exc:
        raise QueueOperationError(
            f"Failed to acknowledge job {message_id!r} in '{target_queue}': {exc}"
        ) from exc
    finally:
        if owns_client:
            redis_client.close()


def get_stream_length(
    queue_name: str | None = None,
    client: redis.Redis | None = None,
) -> int:
    """Return the number of entries currently stored in the Redis Stream."""
    target_queue = queue_name or QUEUE_NAME
    owns_client = client is None
    redis_client = client or get_redis_client()

    try:
        return int(redis_client.xlen(target_queue))
    except RedisError as exc:
        raise QueueOperationError(
            f"Failed to read stream length for '{target_queue}': {exc}"
        ) from exc
    finally:
        if owns_client:
            redis_client.close()


def ping_redis(client: redis.Redis | None = None) -> bool:
    """Verify Redis connectivity and authentication."""
    owns_client = client is None
    redis_client = client or get_redis_client()
    try:
        return bool(redis_client.ping())
    except RedisError:
        return False
    finally:
        if owns_client:
            redis_client.close()
