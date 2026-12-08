"""Service exports for database persistence and Redis task queuing."""

from app.services.db_service import (
    DatabaseOperationError,
    create_finding,
    create_findings_bulk,
    create_scan,
    delete_scan,
    get_findings_by_scan_id,
    get_scan_by_id,
    update_scan_status,
)
from app.services.redis_queue import (
    DEFAULT_SCAN_QUEUE_NAME,
    QueueOperationError,
    build_scan_job_payload,
    consume_scan_job,
    dequeue_scan_job,
    enqueue_scan_job,
    get_queue_length,
    get_redis_client,
    get_redis_url,
    get_scan_queue_name,
    ping_redis,
)

__all__ = [
    "DatabaseOperationError",
    "create_scan",
    "get_scan_by_id",
    "update_scan_status",
    "create_finding",
    "create_findings_bulk",
    "get_findings_by_scan_id",
    "delete_scan",
    "DEFAULT_SCAN_QUEUE_NAME",
    "QueueOperationError",
    "get_scan_queue_name",
    "get_redis_url",
    "get_redis_client",
    "build_scan_job_payload",
    "enqueue_scan_job",
    "consume_scan_job",
    "dequeue_scan_job",
    "get_queue_length",
    "ping_redis",
]
