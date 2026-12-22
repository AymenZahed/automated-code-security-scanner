"""API tests for health, upload validation, retrieval, and integration failures."""

import io
import uuid
import zipfile

import pytest

import app.routes.scans as scans_module
from app.database import SessionLocal
from app.models import Scan
from app.services.minio_service import MinIOStorageError, delete_file
from app.services.redis_service import (
    QUEUE_NAME,
    QueueOperationError,
    get_redis_client,
)


@pytest.fixture(autouse=True)
def _cleanup_scan_queue():
    """Remove jobs enqueued by upload tests from the isolated test Redis."""
    yield

    client = get_redis_client()
    try:
        client.delete(QUEUE_NAME)
    finally:
        client.close()


def create_valid_zip(payload_size=1024):
    """Create a valid ZIP archive; ZIP_STORED keeps byte counts predictable."""
    buffer = io.BytesIO()
    payload = (bytes(range(256)) * ((payload_size + 255) // 256))[:payload_size]

    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("hello.py", payload)

    return buffer.getvalue()


def _upload_file(name):
    return {
        "file": (
            name,
            create_valid_zip(),
            "application/zip",
        )
    }


def _cleanup_scan(scan_id):
    """Delete a scan row and its stored object, tolerating missing resources."""
    db = SessionLocal()
    try:
        scan = db.query(Scan).filter(Scan.id == uuid.UUID(str(scan_id))).first()
        if scan is not None:
            try:
                delete_file(scan.file_path)
            except MinIOStorageError:
                pass
            db.delete(scan)
            db.commit()
    finally:
        db.close()


def _count_scans_by_file_name(file_name):
    db = SessionLocal()
    try:
        return db.query(Scan).filter(Scan.file_name == file_name).count()
    finally:
        db.close()


def test_ui_index_served(client):
    response = client.get("/")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Automated Code Security Scanner" in response.text


def test_health(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "OK"


def test_upload_non_zip(client):
    response = client.post(
        "/scans/upload",
        files={"file": ("test.txt", b"hello", "text/plain")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Only ZIP files are accepted"


def test_upload_valid_zip(client):
    name = f"project_{uuid.uuid4().hex}.zip"

    response = client.post("/scans/upload", files=_upload_file(name))

    try:
        assert response.status_code == 202
        assert response.json()["status"] == "PENDING"
        assert "scan_id" in response.json()
    finally:
        if response.status_code == 202:
            _cleanup_scan(response.json()["scan_id"])


def test_upload_fake_zip(client):
    response = client.post(
        "/scans/upload",
        files={
            "file": (
                "fake.zip",
                b"This is not a ZIP file",
                "application/zip",
            )
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid ZIP archive"


def test_upload_empty_file(client):
    response = client.post(
        "/scans/upload",
        files={"file": ("empty.zip", b"", "application/zip")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Empty file"


def test_upload_file_under_limit(client):
    name = f"project_19mb_{uuid.uuid4().hex}.zip"
    content = create_valid_zip(19 * 1024 * 1024)

    response = client.post(
        "/scans/upload",
        files={"file": (name, content, "application/zip")},
    )

    try:
        assert response.status_code == 202
        assert response.json()["status"] == "PENDING"
    finally:
        if response.status_code == 202:
            _cleanup_scan(response.json()["scan_id"])


def test_upload_file_over_limit(client):
    name = f"project_21mb_{uuid.uuid4().hex}.zip"
    content = create_valid_zip(21 * 1024 * 1024)

    response = client.post(
        "/scans/upload",
        files={"file": (name, content, "application/zip")},
    )

    assert response.status_code == 413
    assert _count_scans_by_file_name(name) == 0


def test_get_unknown_scan_returns_404(client):
    unknown_scan_id = uuid.uuid4()

    response = client.get(f"/scans/{unknown_scan_id}")

    assert response.status_code == 404
    assert response.json()["detail"] == "Scan not found"


def test_get_unknown_scan_findings_returns_404(client):
    unknown_scan_id = uuid.uuid4()

    response = client.get(f"/scans/{unknown_scan_id}/findings")

    assert response.status_code == 404


def test_get_scan_with_invalid_uuid_returns_422(client):
    response = client.get("/scans/not-a-valid-uuid")

    assert response.status_code == 422


def test_upload_then_retrieve_scan_and_findings(client):
    name = f"project_retrieve_{uuid.uuid4().hex}.zip"

    upload = client.post("/scans/upload", files=_upload_file(name))
    assert upload.status_code == 202
    scan_id = upload.json()["scan_id"]

    try:
        scan_response = client.get(f"/scans/{scan_id}")
        assert scan_response.status_code == 200
        scan_body = scan_response.json()
        assert scan_body["scan_id"] == scan_id
        assert scan_body["filename"] == name
        assert scan_body["status"] == "PENDING"

        findings_response = client.get(f"/scans/{scan_id}/findings")
        assert findings_response.status_code == 200
        findings_body = findings_response.json()
        assert findings_body["scan_id"] == scan_id
        assert findings_body["total_findings"] == 0
        assert findings_body["findings"] == []
    finally:
        _cleanup_scan(scan_id)


def test_upload_minio_failure_returns_503(client, monkeypatch):
    name = f"minio_failure_{uuid.uuid4().hex}.zip"

    def fail_upload(*args, **kwargs):
        raise MinIOStorageError("MinIO is down")

    monkeypatch.setattr(scans_module, "upload_file", fail_upload)

    response = client.post("/scans/upload", files=_upload_file(name))

    assert response.status_code == 503
    assert response.json()["detail"] == "MinIO storage error"
    assert _count_scans_by_file_name(name) == 0


def test_upload_db_failure_cleans_minio_object(client, monkeypatch):
    name = f"db_failure_{uuid.uuid4().hex}.zip"
    deleted_objects = []

    monkeypatch.setattr(
        scans_module,
        "upload_file",
        lambda *args, **kwargs: "ignored.zip",
    )
    monkeypatch.setattr(
        scans_module,
        "delete_file",
        lambda object_name: deleted_objects.append(object_name),
    )

    class FailingSession:
        def add(self, obj):
            pass

        def commit(self):
            raise RuntimeError("database is down")

        def rollback(self):
            pass

        def close(self):
            pass

        def query(self, *args, **kwargs):
            return self

        def filter(self, *args, **kwargs):
            return self

        def delete(self):
            return 0

    monkeypatch.setattr(scans_module, "SessionLocal", lambda: FailingSession())

    response = client.post("/scans/upload", files=_upload_file(name))

    assert response.status_code == 503
    assert response.json()["detail"] == "Unable to process the upload"
    assert len(deleted_objects) == 1
    assert deleted_objects[0].endswith(".zip")


def test_upload_redis_failure_cleans_db_and_minio(client, monkeypatch):
    name = f"redis_failure_{uuid.uuid4().hex}.zip"
    deleted_objects = []

    monkeypatch.setattr(
        scans_module,
        "upload_file",
        lambda *args, **kwargs: "ignored.zip",
    )
    monkeypatch.setattr(
        scans_module,
        "delete_file",
        lambda object_name: deleted_objects.append(object_name),
    )

    def fail_enqueue(*args, **kwargs):
        raise QueueOperationError("Redis is down")

    monkeypatch.setattr(scans_module, "enqueue_scan", fail_enqueue)

    response = client.post("/scans/upload", files=_upload_file(name))

    assert response.status_code == 503
    assert response.json()["detail"] == "Unable to process the upload"
    assert len(deleted_objects) == 1
    assert deleted_objects[0].endswith(".zip")
    assert _count_scans_by_file_name(name) == 0
