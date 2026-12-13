"""Tests for Redis connectivity, Redis Streams job submission, consumption, and errors."""

import uuid

import pytest
import redis

from app.services.redis_service import (
    QueueOperationError,
    ack_scan_job,
    consume_scan_job,
    enqueue_scan,
    ensure_consumer_group,
    get_redis_client,
    get_stream_length,
    ping_redis,
)


def test_redis_connectivity():
    assert ping_redis() is True


def test_enqueue_scan_validation():
    scan_id = uuid.uuid4()
    with pytest.raises(ValueError):
        enqueue_scan(scan_id="", object_name="file.zip")

    with pytest.raises(ValueError):
        enqueue_scan(scan_id=scan_id, object_name="   ")


def test_redis_stream_submission_consumption_and_ack():
    test_stream = f"test_scan_jobs_{uuid.uuid4()}"
    test_group = f"test_scan_workers_{uuid.uuid4()}"
    client = get_redis_client()
    first_id = str(uuid.uuid4())
    second_id = str(uuid.uuid4())

    try:
        ensure_consumer_group(
            queue_name=test_stream,
            group_name=test_group,
            client=client,
        )
        # Calling again should ignore BUSYGROUP safely
        ensure_consumer_group(
            queue_name=test_stream,
            group_name=test_group,
            client=client,
        )

        entry_id_1 = enqueue_scan(
            scan_id=first_id,
            object_name=f"{first_id}.zip",
            queue_name=test_stream,
            client=client,
        )
        entry_id_2 = enqueue_scan(
            scan_id=second_id,
            object_name=f"{second_id}.zip",
            queue_name=test_stream,
            client=client,
        )

        assert entry_id_1
        assert entry_id_2
        assert get_stream_length(queue_name=test_stream, client=client) == 2

        consumed_1 = consume_scan_job(
            consumer_name="test-worker-1",
            block_ms=500,
            queue_name=test_stream,
            group_name=test_group,
            client=client,
        )
        assert consumed_1 is not None
        msg_id_1, data_1 = consumed_1
        assert msg_id_1 == entry_id_1
        assert data_1 == {"scan_id": first_id, "object_name": f"{first_id}.zip"}
        assert (
            ack_scan_job(
                msg_id_1,
                queue_name=test_stream,
                group_name=test_group,
                client=client,
            )
            == 1
        )

        consumed_2 = consume_scan_job(
            consumer_name="test-worker-1",
            block_ms=500,
            queue_name=test_stream,
            group_name=test_group,
            client=client,
        )
        assert consumed_2 is not None
        msg_id_2, data_2 = consumed_2
        assert msg_id_2 == entry_id_2
        assert data_2 == {"scan_id": second_id, "object_name": f"{second_id}.zip"}
        assert (
            ack_scan_job(
                msg_id_2,
                queue_name=test_stream,
                group_name=test_group,
                client=client,
            )
            == 1
        )

        pending_summary = client.xpending(test_stream, test_group)
        assert pending_summary["pending"] == 0

        assert (
            consume_scan_job(
                consumer_name="test-worker-1",
                block_ms=100,
                queue_name=test_stream,
                group_name=test_group,
                client=client,
            )
            is None
        )
    finally:
        client.delete(test_stream)
        client.close()


def test_redis_stream_malformed_entry_raises_queue_error():
    test_stream = f"test_scan_jobs_invalid_{uuid.uuid4()}"
    test_group = f"test_scan_workers_invalid_{uuid.uuid4()}"
    client = get_redis_client()

    try:
        ensure_consumer_group(
            queue_name=test_stream,
            group_name=test_group,
            client=client,
        )
        client.xadd(test_stream, {"scan_id": str(uuid.uuid4())})

        with pytest.raises(QueueOperationError):
            consume_scan_job(
                consumer_name="test-worker-1",
                block_ms=200,
                queue_name=test_stream,
                group_name=test_group,
                client=client,
            )
    finally:
        client.delete(test_stream)
        client.close()


def test_redis_connection_failure_handling():
    unreachable_client = redis.Redis(
        host="127.0.0.1",
        port=63999,
        socket_connect_timeout=0.5,
        socket_timeout=0.5,
        decode_responses=True,
    )

    try:
        assert ping_redis(client=unreachable_client) is False

        with pytest.raises(QueueOperationError):
            enqueue_scan(
                scan_id=uuid.uuid4(),
                object_name="unreachable.zip",
                client=unreachable_client,
            )

        with pytest.raises(QueueOperationError):
            consume_scan_job(
                block_ms=100,
                client=unreachable_client,
            )

        with pytest.raises(QueueOperationError):
            ack_scan_job(
                "0-1",
                client=unreachable_client,
            )
    finally:
        unreachable_client.close()


def test_pending_message_can_be_reclaimed_by_another_consumer():
    test_stream = f"test_scan_jobs_pending_{uuid.uuid4()}"
    test_group = f"test_scan_workers_pending_{uuid.uuid4()}"
    client = get_redis_client()
    scan_id = str(uuid.uuid4())

    try:
        ensure_consumer_group(
            queue_name=test_stream,
            group_name=test_group,
            client=client,
        )
        entry_id = enqueue_scan(
            scan_id=scan_id,
            object_name=f"{scan_id}.zip",
            queue_name=test_stream,
            client=client,
        )

        consumed = consume_scan_job(
            consumer_name="worker-that-crashes",
            block_ms=200,
            queue_name=test_stream,
            group_name=test_group,
            client=client,
        )
        assert consumed is not None
        assert consumed[0] == entry_id
        assert client.xpending(test_stream, test_group)["pending"] == 1

        claimed = client.xautoclaim(
            test_stream,
            test_group,
            "recovery-worker",
            min_idle_time=0,
            start_id="0-0",
            count=1,
        )
        assert claimed[1], "expected the pending message to be reclaimed"

        recovered_id, recovered_data = claimed[1][0]
        assert recovered_id == entry_id
        assert recovered_data["scan_id"] == scan_id

        assert (
            ack_scan_job(
                recovered_id,
                queue_name=test_stream,
                group_name=test_group,
                client=client,
            )
            == 1
        )
        assert client.xpending(test_stream, test_group)["pending"] == 0
    finally:
        client.delete(test_stream)
        client.close()


def test_multiple_consumers_receive_distinct_jobs():
    test_stream = f"test_scan_jobs_multi_{uuid.uuid4()}"
    test_group = f"test_scan_workers_multi_{uuid.uuid4()}"
    client = get_redis_client()
    scan_ids = [str(uuid.uuid4()), str(uuid.uuid4())]

    try:
        ensure_consumer_group(
            queue_name=test_stream,
            group_name=test_group,
            client=client,
        )
        for scan_id in scan_ids:
            enqueue_scan(
                scan_id=scan_id,
                object_name=f"{scan_id}.zip",
                queue_name=test_stream,
                client=client,
            )

        first = consume_scan_job(
            consumer_name="worker-1",
            block_ms=200,
            queue_name=test_stream,
            group_name=test_group,
            client=client,
        )
        second = consume_scan_job(
            consumer_name="worker-2",
            block_ms=200,
            queue_name=test_stream,
            group_name=test_group,
            client=client,
        )

        assert first is not None and second is not None
        assert {first[1]["scan_id"], second[1]["scan_id"]} == set(scan_ids)
        assert first[0] != second[0]

        for message_id in (first[0], second[0]):
            assert (
                ack_scan_job(
                    message_id,
                    queue_name=test_stream,
                    group_name=test_group,
                    client=client,
                )
                == 1
            )

        assert client.xpending(test_stream, test_group)["pending"] == 0
    finally:
        client.delete(test_stream)
        client.close()
