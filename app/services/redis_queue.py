"""Redis task queue configuration, job submission, and job consumption."""

from datetime import datetime, timezone
import json
import os
from typing import Any
from urllib.parse import quote
from uuid import UUID

import redis
from redis.exceptions import RedisError


DEFAULT_SCAN_QUEUE_NAME = "scan_jobs"


class QueueOperationError(Exception):
    """Raised when a Redis queue operation or message parsing fails."""


def get_scan_queue_name() -> str:
    """Return the configured Redis list key for scan jobs."""
    return os.getenv("SCAN_QUEUE_NAME", DEFAULT_SCAN_QUEUE_NAME)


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


def get_redis_client(socket_timeout: float | None = 5.0) -> redis.Redis:
    """Create a configured Redis client with connection timeouts."""
    return redis.Redis.from_url(
        get_redis_url(),
        decode_responses=True,
        socket_connect_timeout=5.0,
        socket_timeout=socket_timeout,
    )


def build_scan_job_payload(
    scan_id: UUID | str,
    file_path: str,
    file_name: str | None = None,
    created_at: str | None = None,
) -> dict[str, Any]:
    """Build and validate the JSON-serializable scan job message."""
    if not isinstance(file_path, str) or not file_path.strip():
        raise ValueError("file_path must be a non-empty MinIO object reference")

    payload: dict[str, Any] = {
        "scan_id": str(scan_id),
        "file_path": file_path.strip(),
        "created_at": created_at or datetime.now(timezone.utc).isoformat(),
    }
    if file_name is not None:
        payload["file_name"] = file_name
    return payload


def _parse_scan_job_payload(raw_message: str) -> dict[str, Any]:
    """Deserialize and validate a raw JSON job payload popped from Redis."""
    try:
        payload = json.loads(raw_message)
    except json.JSONDecodeError as exc:
        raise QueueOperationError(f"Invalid JSON in scan job message: {exc}") from exc

    if not isinstance(payload, dict):
        raise QueueOperationError("Scan job payload must be a JSON object")

    for required_field in ("scan_id", "file_path"):
        value = payload.get(required_field)
        if not isinstance(value, str) or not value.strip():
            raise QueueOperationError(
                f"Scan job payload missing valid '{required_field}'"
            )

    return payload


def enqueue_scan_job(
    scan_id: UUID | str,
    file_path: str,
    file_name: str | None = None,
    queue_name: str | None = None,
    client: redis.Redis | None = None,
) -> dict[str, Any]:
    """Push a scan job onto the Redis queue (FIFO via LPUSH/BRPOP)."""
    payload = build_scan_job_payload(
        scan_id=scan_id,
        file_path=file_path,
        file_name=file_name,
    )
    target_queue = queue_name or get_scan_queue_name()
    redis_client = client or get_redis_client()

    try:
        redis_client.lpush(target_queue, json.dumps(payload))
        return payload
    except RedisError as exc:
        raise QueueOperationError(
            f"Failed to enqueue scan job {payload['scan_id']} to '{target_queue}': {exc}"
        ) from exc


def consume_scan_job(
    timeout: int = 5,
    queue_name: str | None = None,
    client: redis.Redis | None = None,
) -> dict[str, Any] | None:
    """Blocking pop of the next scan job from Redis, or None if timed out."""
    target_queue = queue_name or get_scan_queue_name()
    socket_timeout = None if timeout == 0 else float(timeout) + 5.0
    redis_client = client or get_redis_client(socket_timeout=socket_timeout)

    try:
        result = redis_client.brpop(target_queue, timeout=timeout)
    except RedisError as exc:
        raise QueueOperationError(
            f"Failed to consume scan job from '{target_queue}': {exc}"
        ) from exc

    if result is None:
        return None

    _, raw_message = result
    return _parse_scan_job_payload(raw_message)


def dequeue_scan_job(
    queue_name: str | None = None,
    client: redis.Redis | None = None,
) -> dict[str, Any] | None:
    """Non-blocking pop of the next scan job from Redis, or None if empty."""
    target_queue = queue_name or get_scan_queue_name()
    redis_client = client or get_redis_client()

    try:
        raw_message = redis_client.rpop(target_queue)
    except RedisError as exc:
        raise QueueOperationError(
            f"Failed to dequeue scan job from '{target_queue}': {exc}"
        ) from exc

    if raw_message is None:
        return None

    return _parse_scan_job_payload(raw_message)


def get_queue_length(
    queue_name: str | None = None,
    client: redis.Redis | None = None,
) -> int:
    """Return the current number of pending jobs in the Redis scan queue."""
    target_queue = queue_name or get_scan_queue_name()
    redis_client = client or get_redis_client()
    try:
        return int(redis_client.llen(target_queue))
    except RedisError as exc:
        raise QueueOperationError(
            f"Failed to read queue length for '{target_queue}': {exc}"
        ) from exc


def ping_redis(client: redis.Redis | None = None) -> bool:
    """Verify Redis connectivity and authentication."""
    redis_client = client or get_redis_client()
    try:
        return bool(redis_client.ping())
    except RedisError:
        return False
