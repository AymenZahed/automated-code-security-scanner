"""Integration tests for Redis Streams retry, XAUTOCLAIM recovery, DLQ, and DB consistency."""

import uuid

import pytest
import redis

from app.database import SessionLocal
from app.services.db_service import (
    create_scan,
    delete_scan,
    get_findings_by_scan_id,
    get_scan_by_id,
)
from app.services.minio_service import MinIOStorageError
from app.services.redis_service import enqueue_scan, get_redis_client
import worker.main as worker


class _StopWorkerLoop(BaseException):
    """Control-flow signal to stop worker.main() cleanly once the test queue drains."""


def _create_scan_record() -> uuid.UUID:
    scan_id = uuid.uuid4()
    db = SessionLocal()
    try:
        create_scan(
            db,
            file_name="recovery-test.zip",
            file_path=f"{scan_id}.zip",
            scan_id=scan_id,
        )
    finally:
        db.close()
    return scan_id


def _cleanup_scan_record(scan_id: uuid.UUID) -> None:
    db = SessionLocal()
    try:
        delete_scan(db, scan_id)
    finally:
        db.close()


def _wrap_stop_when_idle(client: redis.Redis) -> None:
    """Shorten block timeout and raise _StopWorkerLoop once real xreadgroup returns empty."""
    original_xreadgroup = client.xreadgroup

    def xreadgroup_until_empty(groupname, consumername, streams, count=None, block=None):
        result = original_xreadgroup(
            groupname,
            consumername,
            streams,
            count=count,
            block=50,
        )
        if not result:
            raise _StopWorkerLoop()
        return result

    client.xreadgroup = xreadgroup_until_empty


def test_real_retry_increments_attempts_and_acks_previous_entry():
    client = get_redis_client()
    suffix = uuid.uuid4().hex
    queue = f"test_retry_jobs_{suffix}"
    group = f"test_retry_group_{suffix}"
    dlq = f"test_retry_dlq_{suffix}"
    scan_id = _create_scan_record()

    orig_queue, orig_group, orig_dlq = worker.QUEUE_NAME, worker.GROUP_NAME, worker.DLQ_NAME
    worker.QUEUE_NAME, worker.GROUP_NAME, worker.DLQ_NAME = queue, group, dlq

    try:
        client.xgroup_create(queue, group, id="0", mkstream=True)
        first_msg_id = enqueue_scan(
            scan_id=str(scan_id),
            object_name=f"{scan_id}.zip",
            queue_name=queue,
            client=client,
        )

        delivered = client.xreadgroup(group, "worker-retry-1", {queue: ">"}, count=1)
        assert len(delivered) == 1
        _, entries = delivered[0]
        read_msg_id, read_data = entries[0]
        assert read_msg_id == first_msg_id
        assert client.xpending(queue, group)["pending"] == 1

        worker.handle_failed_job(
            client,
            read_msg_id,
            read_data,
            RuntimeError("Transient failure"),
        )

        # Previous pending entry is acknowledged and replaced by a retry entry with attempts=1
        assert client.xpending(queue, group)["pending"] == 0
        stream_entries = client.xrange(queue)
        assert len(stream_entries) == 2
        retry_msg_id, retry_data = stream_entries[1]
        assert retry_msg_id != first_msg_id
        assert retry_data == {
            "scan_id": str(scan_id),
            "object_name": f"{scan_id}.zip",
            "attempts": "1",
        }
        assert client.xlen(dlq) == 0

        db = SessionLocal()
        try:
            scan = get_scan_by_id(db, scan_id)
            assert scan is not None
            assert scan.status == "PENDING"
        finally:
            db.close()
    finally:
        worker.QUEUE_NAME, worker.GROUP_NAME, worker.DLQ_NAME = orig_queue, orig_group, orig_dlq
        client.delete(queue, dlq)
        client.close()
        _cleanup_scan_record(scan_id)


def test_real_permanent_failure_moves_to_dlq_and_marks_scan_failed(monkeypatch):
    client = get_redis_client()
    suffix = uuid.uuid4().hex
    queue = f"test_perm_jobs_{suffix}"
    group = f"test_perm_group_{suffix}"
    dlq = f"test_perm_dlq_{suffix}"
    scan_id = _create_scan_record()

    _wrap_stop_when_idle(client)

    monkeypatch.setattr(worker, "QUEUE_NAME", queue)
    monkeypatch.setattr(worker, "GROUP_NAME", group)
    monkeypatch.setattr(worker, "DLQ_NAME", dlq)
    monkeypatch.setattr(worker, "MAX_RETRIES", 1)
    monkeypatch.setattr(worker, "PENDING_MIN_IDLE_TIME", 0)
    monkeypatch.setattr(worker, "get_redis_client", lambda: client)

    def fail_download(*args, **kwargs):
        raise MinIOStorageError("archive missing in MinIO")

    monkeypatch.setattr(worker, "download_file", fail_download)

    try:
        enqueue_scan(
            scan_id=str(scan_id),
            object_name=f"{scan_id}.zip",
            queue_name=queue,
            client=client,
        )

        try:
            worker.main()
        except _StopWorkerLoop:
            pass

        # Job was retried once (total 2 stream entries: initial + 1 retry) and then moved to DLQ
        assert client.xlen(queue) == 2
        assert client.xpending(queue, group)["pending"] == 0

        dlq_entries = client.xrange(dlq)
        assert len(dlq_entries) == 1
        _, dlq_data = dlq_entries[0]
        assert dlq_data["scan_id"] == str(scan_id)
        assert dlq_data["object_name"] == f"{scan_id}.zip"
        assert dlq_data["attempts"] == "1"
        assert "archive missing in MinIO" in dlq_data["error"]

        db = SessionLocal()
        try:
            scan = get_scan_by_id(db, scan_id)
            assert scan is not None
            assert scan.status == "FAILED"
            assert get_findings_by_scan_id(db, scan_id) == []
        finally:
            db.close()
    finally:
        client.delete(queue, dlq)
        client.close()
        _cleanup_scan_record(scan_id)


def test_real_xautoclaim_recovers_abandoned_pending_job_and_completes_scan(monkeypatch):
    client = get_redis_client()
    suffix = uuid.uuid4().hex
    queue = f"test_recover_jobs_{suffix}"
    group = f"test_recover_group_{suffix}"
    dlq = f"test_recover_dlq_{suffix}"
    scan_id = _create_scan_record()

    _wrap_stop_when_idle(client)

    monkeypatch.setattr(worker, "QUEUE_NAME", queue)
    monkeypatch.setattr(worker, "GROUP_NAME", group)
    monkeypatch.setattr(worker, "DLQ_NAME", dlq)
    monkeypatch.setattr(worker, "CONSUMER_NAME", "recovery-worker")
    monkeypatch.setattr(worker, "PENDING_MIN_IDLE_TIME", 0)
    monkeypatch.setattr(worker, "get_redis_client", lambda: client)
    monkeypatch.setattr(worker, "download_file", lambda *args, **kwargs: None)
    monkeypatch.setattr(worker, "extract_zip", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        worker,
        "run_bandit",
        lambda directory: [
            {
                "test_id": "B105",
                "issue_severity": "UNDEFINED",
                "issue_text": "Severity normalized safely",
                "filename": "app/settings.py",
                "line_number": 7,
            }
        ],
    )

    try:
        client.xgroup_create(queue, group, id="0", mkstream=True)
        entry_id = enqueue_scan(
            scan_id=str(scan_id),
            object_name=f"{scan_id}.zip",
            queue_name=queue,
            client=client,
        )

        # Simulate a worker reading the job and crashing before XACK
        abandoned = client.xreadgroup(group, "crashed-worker", {queue: ">"}, count=1)
        assert abandoned[0][1][0][0] == entry_id
        assert client.xpending(queue, group)["pending"] == 1

        try:
            worker.main()
        except _StopWorkerLoop:
            pass

        assert client.xpending(queue, group)["pending"] == 0
        assert client.xlen(dlq) == 0

        db = SessionLocal()
        try:
            scan = get_scan_by_id(db, scan_id)
            assert scan is not None
            assert scan.status == "COMPLETED"
            findings = get_findings_by_scan_id(db, scan_id)
            assert len(findings) == 1
            assert findings[0].severity == "low"
            assert findings[0].rule_id == "B105"
        finally:
            db.close()
    finally:
        client.delete(queue, dlq)
        client.close()
        _cleanup_scan_record(scan_id)


def test_worker_reconnects_after_redis_error_and_acks_malformed_entry(monkeypatch):
    client = get_redis_client()
    suffix = uuid.uuid4().hex
    queue = f"test_reconn_jobs_{suffix}"
    group = f"test_reconn_group_{suffix}"
    dlq = f"test_reconn_dlq_{suffix}"

    class _FailingClient:
        def __init__(self):
            self.closed = False

        def xgroup_create(self, *args, **kwargs):
            raise redis.ConnectionError("Simulated Redis restart")

        def close(self):
            self.closed = True

    failing_client = _FailingClient()
    clients = iter([failing_client, client])

    _wrap_stop_when_idle(client)

    monkeypatch.setattr(worker, "QUEUE_NAME", queue)
    monkeypatch.setattr(worker, "GROUP_NAME", group)
    monkeypatch.setattr(worker, "DLQ_NAME", dlq)
    monkeypatch.setattr(worker, "PENDING_MIN_IDLE_TIME", 0)
    monkeypatch.setattr(worker, "get_redis_client", lambda: next(clients))
    monkeypatch.setattr(worker.time, "sleep", lambda seconds: None)

    try:
        # Push a malformed stream entry missing object_name
        client.xadd(queue, {"scan_id": str(uuid.uuid4())})

        try:
            worker.main()
        except _StopWorkerLoop:
            pass

        assert failing_client.closed is True
        # Malformed entry should be acknowledged so it does not block XPENDING
        assert client.xpending(queue, group)["pending"] == 0
    finally:
        client.delete(queue, dlq)
        client.close()
