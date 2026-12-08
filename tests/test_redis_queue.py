"""Tests for Redis connectivity, scan job submission, consumption, and failures."""

import uuid

import pytest
import redis

from app.services.redis_queue import (
    QueueOperationError,
    build_scan_job_payload,
    consume_scan_job,
    dequeue_scan_job,
    enqueue_scan_job,
    get_queue_length,
    get_redis_client,
    ping_redis,
)


def test_redis_connectivity():
    assert ping_redis() is True


def test_build_scan_job_payload():
    scan_id = uuid.uuid4()
    payload = build_scan_job_payload(
        scan_id=scan_id,
        file_path=f"scans/{scan_id}.zip",
        file_name="repo.zip",
    )
    assert payload["scan_id"] == str(scan_id)
    assert payload["file_path"] == f"scans/{scan_id}.zip"
    assert payload["file_name"] == "repo.zip"
    assert "created_at" in payload

    with pytest.raises(ValueError):
        build_scan_job_payload(scan_id=scan_id, file_path="   ")


def test_redis_job_submission_and_fifo_consumption():
    test_queue = f"test_scan_jobs_{uuid.uuid4()}"
    client = get_redis_client()
    first_id = str(uuid.uuid4())
    second_id = str(uuid.uuid4())

    try:
        submitted_1 = enqueue_scan_job(
            scan_id=first_id,
            file_path=f"scans/{first_id}.zip",
            file_name="first.zip",
            queue_name=test_queue,
            client=client,
        )
        submitted_2 = enqueue_scan_job(
            scan_id=second_id,
            file_path=f"scans/{second_id}.zip",
            file_name="second.zip",
            queue_name=test_queue,
            client=client,
        )

        assert get_queue_length(queue_name=test_queue, client=client) == 2

        consumed_1 = consume_scan_job(timeout=1, queue_name=test_queue, client=client)
        assert consumed_1 == submitted_1

        consumed_2 = dequeue_scan_job(queue_name=test_queue, client=client)
        assert consumed_2 == submitted_2

        assert get_queue_length(queue_name=test_queue, client=client) == 0
        assert dequeue_scan_job(queue_name=test_queue, client=client) is None
        assert consume_scan_job(timeout=1, queue_name=test_queue, client=client) is None
    finally:
        client.delete(test_queue)


def test_redis_invalid_payload_raises_queue_error():
    test_queue = f"test_scan_jobs_invalid_{uuid.uuid4()}"
    client = get_redis_client()

    try:
        client.lpush(test_queue, "{not-valid-json")
        with pytest.raises(QueueOperationError):
            dequeue_scan_job(queue_name=test_queue, client=client)

        client.lpush(test_queue, '{"scan_id": "123"}')
        with pytest.raises(QueueOperationError):
            dequeue_scan_job(queue_name=test_queue, client=client)
    finally:
        client.delete(test_queue)


def test_redis_connection_failure_handling():
    unreachable_client = redis.Redis(
        host="127.0.0.1",
        port=63999,
        socket_connect_timeout=0.5,
        socket_timeout=0.5,
        decode_responses=True,
    )

    assert ping_redis(client=unreachable_client) is False

    with pytest.raises(QueueOperationError):
        enqueue_scan_job(
            scan_id=uuid.uuid4(),
            file_path="scans/unreachable.zip",
            client=unreachable_client,
        )

    with pytest.raises(QueueOperationError):
        consume_scan_job(timeout=1, client=unreachable_client)
