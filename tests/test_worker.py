
import io
import uuid
import zipfile

import pytest

from app.database import SessionLocal
from app.services.db_service import (
    create_finding,
    create_scan,
    delete_scan,
    get_findings_by_scan_id,
    get_scan_by_id,
)
from app.services.minio_service import MinIOStorageError

import worker.main as worker


# --------------------------------------------------
# Fake Redis pipeline for Retry and DLQ tests
# --------------------------------------------------

class FakePipeline:
    def __init__(self):
        self.commands = []

    def xadd(self, stream, data):
        self.commands.append(("xadd", stream, data))
        return self

    def xack(self, stream, group, message_id):
        self.commands.append(("xack", stream, group, message_id))
        return self

    def execute(self):
        return self.commands


class FakeRedis:
    def __init__(self):
        self.pipe = FakePipeline()

    def pipeline(self, transaction=True):
        return self.pipe


# --------------------------------------------------
# Test 1: Retry
# --------------------------------------------------

def test_failed_job_is_retried():
    client = FakeRedis()

    data = {
        "scan_id": "123",
        "object_name": "123.zip",
        "attempts": "0",
    }

    worker.handle_failed_job(
        client,
        "message-1",
        data,
        RuntimeError("Test error"),
    )

    commands = client.pipe.commands

    assert commands[0][0] == "xadd"
    assert commands[0][1] == worker.QUEUE_NAME
    assert commands[0][2]["attempts"] == "1"

    assert commands[1] == (
        "xack",
        worker.QUEUE_NAME,
        worker.GROUP_NAME,
        "message-1",
    )


# --------------------------------------------------
# Test 2: Dead Letter Queue
# --------------------------------------------------

def test_exhausted_job_is_moved_to_dlq(monkeypatch):
    client = FakeRedis()
    marked_scans = []

    monkeypatch.setattr(
        worker,
        "mark_scan_failed",
        lambda scan_id: marked_scans.append(scan_id),
    )

    data = {
        "scan_id": "123",
        "object_name": "123.zip",
        "attempts": str(worker.MAX_RETRIES),
    }

    worker.handle_failed_job(
        client,
        "message-2",
        data,
        RuntimeError("Permanent test error"),
    )

    commands = client.pipe.commands

    assert commands[0][0] == "xadd"
    assert commands[0][1] == worker.DLQ_NAME
    assert commands[0][2]["attempts"] == str(worker.MAX_RETRIES)
    assert commands[0][2]["error"] == "Permanent test error"

    assert commands[1] == (
        "xack",
        worker.QUEUE_NAME,
        worker.GROUP_NAME,
        "message-2",
    )

    assert marked_scans == ["123"]


# --------------------------------------------------
# Fake Redis client for main() tests
# --------------------------------------------------

class StopWorker(BaseException):
    pass


class FakeMainRedis:
    def __init__(self, message):
        self.message = message
        self.claim_calls = []
        self.ack_calls = []
        self.close_called = False
        self.iterations = 0

    def xgroup_create(self, *args, **kwargs):
        pass

    def xautoclaim(self, *args, **kwargs):
        self.claim_calls.append((args, kwargs))
        self.iterations += 1

        if self.iterations == 1:
            return ["0-0", [self.message], []]

        raise StopWorker()

    def xack(self, *args):
        self.ack_calls.append(args)

    def close(self):
        self.close_called = True


# --------------------------------------------------
# Test 3: Recover pending jobs with XAUTOCLAIM
# --------------------------------------------------

def test_main_recovers_pending_job_with_xautoclaim(monkeypatch):
    message = (
        "message-1",
        {"scan_id": "123", "object_name": "123.zip"},
    )

    client = FakeMainRedis(message)
    processed = []

    monkeypatch.setattr(
        worker,
        "get_redis_client",
        lambda: client,
    )

    monkeypatch.setattr(
        worker,
        "process_scan",
        lambda scan_id, object_name: processed.append(
            (scan_id, object_name)
        ),
    )

    try:
        worker.main()
    except StopWorker:
        pass

    assert len(client.claim_calls) == 2

    args, kwargs = client.claim_calls[0]

    assert args == (
        worker.QUEUE_NAME,
        worker.GROUP_NAME,
        worker.CONSUMER_NAME,
    )

    assert kwargs["min_idle_time"] == worker.PENDING_MIN_IDLE_TIME

    assert processed == [("123", "123.zip")]
    assert client.close_called


# --------------------------------------------------
# Test 4: Acknowledge successful jobs
# --------------------------------------------------

def test_main_acknowledges_job_after_success(monkeypatch):
    message = (
        "message-2",
        {"scan_id": "123", "object_name": "123.zip"},
    )

    client = FakeMainRedis(message)

    monkeypatch.setattr(
        worker,
        "get_redis_client",
        lambda: client,
    )

    monkeypatch.setattr(
        worker,
        "process_scan",
        lambda *args: None,
    )

    try:
        worker.main()
    except StopWorker:
        pass

    assert client.ack_calls == [
        (
            worker.QUEUE_NAME,
            worker.GROUP_NAME,
            "message-2",
        )
    ]


# --------------------------------------------------
# Test 5: Failed jobs are handled without direct XACK
# --------------------------------------------------

def test_main_does_not_acknowledge_failed_job_directly(monkeypatch):
    message = (
        "message-3",
        {"scan_id": "123", "object_name": "123.zip"},
    )

    client = FakeMainRedis(message)
    handled = []

    monkeypatch.setattr(
        worker,
        "get_redis_client",
        lambda: client,
    )

    def fail_processing(*args):
        raise RuntimeError("Processing failed")

    monkeypatch.setattr(
        worker,
        "process_scan",
        fail_processing,
    )

    monkeypatch.setattr(
        worker,
        "handle_failed_job",
        lambda *args: handled.append(args),
    )

    try:
        worker.main()
    except StopWorker:
        pass

    assert client.ack_calls == []
    assert len(handled) == 1
    assert handled[0][1] == "message-3"
    assert isinstance(handled[0][3], RuntimeError)


# --------------------------------------------------
# Helpers for process_scan / extraction tests
# --------------------------------------------------

def _create_scan():
    scan_id = uuid.uuid4()
    db = SessionLocal()
    try:
        create_scan(
            db,
            file_name="project.zip",
            file_path=f"{scan_id}.zip",
            scan_id=scan_id,
        )
    finally:
        db.close()
    return scan_id


def _get_status(scan_id):
    db = SessionLocal()
    try:
        scan = get_scan_by_id(db, scan_id)
        return scan.status if scan is not None else None
    finally:
        db.close()


def _cleanup_scan(scan_id):
    db = SessionLocal()
    try:
        delete_scan(db, scan_id)
    finally:
        db.close()


def _write_zip(path, entries):
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in entries:
            archive.writestr(name, data)


# --------------------------------------------------
# Test 6: process_scan success persists findings and status
# --------------------------------------------------

def test_process_scan_completes_and_persists_findings(monkeypatch):
    scan_id = _create_scan()

    monkeypatch.setattr(worker, "download_file", lambda *args, **kwargs: None)
    monkeypatch.setattr(worker, "extract_zip", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        worker,
        "run_bandit",
        lambda directory: [
            {
                "test_id": "B105",
                "issue_severity": "MEDIUM",
                "issue_text": "Hardcoded password",
                "filename": "app/config.py",
                "line_number": 12,
            },
            {
                "test_id": "B101",
                "issue_severity": "LOW",
                "issue_text": "Use of assert",
                "filename": "app/main.py",
                "line_number": 4,
            },
        ],
    )

    try:
        worker.process_scan(str(scan_id), f"{scan_id}.zip")

        db = SessionLocal()
        try:
            scan = get_scan_by_id(db, scan_id)
            assert scan.status == "COMPLETED"

            findings = get_findings_by_scan_id(db, scan_id)
            assert [(f.rule_id, f.severity, f.line_start) for f in findings] == [
                ("B105", "medium", 12),
                ("B101", "low", 4),
            ]
        finally:
            db.close()
    finally:
        _cleanup_scan(scan_id)


def test_process_scan_replaces_previous_findings(monkeypatch):
    scan_id = _create_scan()

    db = SessionLocal()
    try:
        create_finding(
            db,
            scan_id=scan_id,
            rule_id="B999",
            severity="low",
            message="stale finding",
            file_path="old.py",
            line_start=1,
        )
    finally:
        db.close()

    monkeypatch.setattr(worker, "download_file", lambda *args, **kwargs: None)
    monkeypatch.setattr(worker, "extract_zip", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        worker,
        "run_bandit",
        lambda directory: [
            {
                "test_id": "B105",
                "issue_severity": "HIGH",
                "issue_text": "fresh finding",
                "filename": "new.py",
                "line_number": 2,
            }
        ],
    )

    try:
        worker.process_scan(str(scan_id), f"{scan_id}.zip")

        db = SessionLocal()
        try:
            findings = get_findings_by_scan_id(db, scan_id)
            assert [finding.rule_id for finding in findings] == ["B105"]
        finally:
            db.close()
    finally:
        _cleanup_scan(scan_id)


# --------------------------------------------------
# Test 7: process_scan failures
# --------------------------------------------------

def test_process_scan_sets_processing_before_minio_failure(monkeypatch):
    scan_id = _create_scan()

    def fail_download(*args, **kwargs):
        raise MinIOStorageError("object is missing")

    monkeypatch.setattr(worker, "download_file", fail_download)

    try:
        with pytest.raises(MinIOStorageError):
            worker.process_scan(str(scan_id), f"{scan_id}.zip")

        assert _get_status(scan_id) == "PROCESSING"
    finally:
        _cleanup_scan(scan_id)


def test_process_scan_raises_on_bandit_failure(monkeypatch):
    scan_id = _create_scan()

    monkeypatch.setattr(worker, "download_file", lambda *args, **kwargs: None)
    monkeypatch.setattr(worker, "extract_zip", lambda *args, **kwargs: None)

    def fail_bandit(directory):
        raise RuntimeError("Bandit execution failed")

    monkeypatch.setattr(worker, "run_bandit", fail_bandit)

    try:
        with pytest.raises(RuntimeError, match="Bandit"):
            worker.process_scan(str(scan_id), f"{scan_id}.zip")

        assert _get_status(scan_id) == "PROCESSING"
    finally:
        _cleanup_scan(scan_id)


def test_process_scan_unknown_scan_raises(monkeypatch):
    monkeypatch.setattr(worker, "download_file", lambda *args, **kwargs: None)

    with pytest.raises(ValueError, match="not found"):
        worker.process_scan(str(uuid.uuid4()), "missing.zip")


def test_mark_scan_failed_sets_failed_status():
    scan_id = _create_scan()

    try:
        worker.mark_scan_failed(str(scan_id))
        assert _get_status(scan_id) == "FAILED"
    finally:
        _cleanup_scan(scan_id)


# --------------------------------------------------
# Test 8: ZIP extraction safety and resource limits
# --------------------------------------------------

def test_extract_zip_rejects_path_traversal(tmp_path):
    zip_path = tmp_path / "evil.zip"
    _write_zip(zip_path, [("../evil.txt", b"x")])

    with pytest.raises(ValueError, match="invalid file path"):
        worker.extract_zip(zip_path, tmp_path / "out")


def test_extract_zip_rejects_too_many_files(tmp_path, monkeypatch):
    monkeypatch.setattr(worker, "MAX_ZIP_FILES", 2)
    zip_path = tmp_path / "many.zip"
    _write_zip(
        zip_path,
        [("a.py", b"a"), ("b.py", b"b"), ("c.py", b"c")],
    )

    with pytest.raises(ValueError, match="too many files"):
        worker.extract_zip(zip_path, tmp_path / "out")


def test_extract_zip_rejects_expanded_size(tmp_path, monkeypatch):
    monkeypatch.setattr(worker, "MAX_UNCOMPRESSED_BYTES", 10)
    zip_path = tmp_path / "big.zip"
    _write_zip(zip_path, [("big.py", b"A" * 100)])

    with pytest.raises(ValueError, match="uncompressed size"):
        worker.extract_zip(zip_path, tmp_path / "out")


def test_extract_zip_writes_safe_files(tmp_path):
    zip_path = tmp_path / "ok.zip"
    _write_zip(zip_path, [("pkg/app.py", b"print('ok')")])
    output_dir = tmp_path / "out"

    worker.extract_zip(zip_path, output_dir)

    assert (output_dir / "pkg" / "app.py").read_bytes() == b"print('ok')"


# --------------------------------------------------
# Test 9: limited integration through real extract + Bandit
# --------------------------------------------------

def test_process_scan_integration_with_real_bandit(monkeypatch):
    scan_id = _create_scan()

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "vuln.py",
            "import subprocess\n\nsubprocess.call('ls', shell=True)\n",
        )
    archive_bytes = buffer.getvalue()

    def fake_download(object_name, destination):
        from pathlib import Path

        Path(destination).write_bytes(archive_bytes)

    monkeypatch.setattr(worker, "download_file", fake_download)

    try:
        worker.process_scan(str(scan_id), f"{scan_id}.zip")

        db = SessionLocal()
        try:
            scan = get_scan_by_id(db, scan_id)
            findings = get_findings_by_scan_id(db, scan_id)

            assert scan.status == "COMPLETED"
            assert findings, "Bandit should report at least one finding"
            assert any(finding.rule_id.startswith("B") for finding in findings)
        finally:
            db.close()
    finally:
        _cleanup_scan(scan_id)


# --------------------------------------------------
# Test 10: Dead Letter Queue with a real Redis client
# --------------------------------------------------

def test_failed_job_moves_to_real_dlq(monkeypatch):
    from app.services.redis_service import get_redis_client

    client = get_redis_client()
    suffix = uuid.uuid4().hex
    queue = f"test_worker_jobs_{suffix}"
    group = f"test_worker_group_{suffix}"
    dlq = f"test_worker_dlq_{suffix}"

    monkeypatch.setattr(worker, "QUEUE_NAME", queue)
    monkeypatch.setattr(worker, "GROUP_NAME", group)
    monkeypatch.setattr(worker, "DLQ_NAME", dlq)
    monkeypatch.setattr(worker, "mark_scan_failed", lambda scan_id: None)

    message_id = client.xadd(queue, {"scan_id": "123", "object_name": "123.zip"})
    client.xgroup_create(queue, group, id="0", mkstream=True)

    data = {
        "scan_id": "123",
        "object_name": "123.zip",
        "attempts": str(worker.MAX_RETRIES),
    }

    try:
        worker.handle_failed_job(
            client,
            message_id,
            data,
            RuntimeError("permanent"),
        )

        entries = client.xrange(dlq)
        assert len(entries) == 1
        _, fields = entries[0]
        assert fields["scan_id"] == "123"
        assert fields["attempts"] == str(worker.MAX_RETRIES)
        assert fields["error"] == "permanent"
        assert client.xpending(queue, group)["pending"] == 0
    finally:
        client.delete(queue, dlq)
        client.close()
