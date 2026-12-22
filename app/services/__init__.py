"""Service exports for database persistence and Redis Streams task queuing."""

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
from app.services.redis_service import (
    GROUP_NAME,
    QUEUE_NAME,
    QueueOperationError,
    ack_scan_job,
    consume_scan_job,
    enqueue_scan,
    ensure_consumer_group,
    get_redis_client,
    get_redis_url,
    get_stream_length,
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
    "QUEUE_NAME",
    "GROUP_NAME",
    "QueueOperationError",
    "get_redis_url",
    "get_redis_client",
    "enqueue_scan",
    "ensure_consumer_group",
    "consume_scan_job",
    "ack_scan_job",
    "get_stream_length",
    "ping_redis",
]
