"""MinIO service tests: bucket setup, upload/download/delete, and failures."""

import io
import uuid

import pytest

from app.services import minio_service
from app.services.minio_service import MinIOStorageError


class FakeResponse:
    def __init__(self, data):
        self._data = data
        self.closed = False
        self.released = False

    def stream(self, chunk_size):
        for index in range(0, len(self._data), chunk_size):
            yield self._data[index : index + chunk_size]

    def close(self):
        self.closed = True

    def release_conn(self):
        self.released = True


class FakeMinio:
    def __init__(self, exists=False, data=b""):
        self.exists = exists
        self.data = data
        self.made_buckets = []
        self.put_objects = {}
        self.removed_objects = []
        self.get_error = None
        self.put_error = None
        self.remove_error = None
        self.exists_error = None
        self.last_response = None

    def bucket_exists(self, bucket):
        if self.exists_error is not None:
            raise self.exists_error
        return self.exists

    def make_bucket(self, bucket):
        self.exists = True
        self.made_buckets.append(bucket)

    def put_object(self, bucket, object_name, data, length, content_type=None):
        if self.put_error is not None:
            raise self.put_error
        self.put_objects[object_name] = {
            "bucket": bucket,
            "data": data.read(),
            "length": length,
            "content_type": content_type,
        }

    def get_object(self, bucket, object_name):
        if self.get_error is not None:
            raise self.get_error
        self.last_response = FakeResponse(self.data)
        return self.last_response

    def remove_object(self, bucket, object_name):
        if self.remove_error is not None:
            raise self.remove_error
        self.removed_objects.append(object_name)


def test_ensure_bucket_creates_missing_bucket(monkeypatch):
    fake = FakeMinio(exists=False)
    monkeypatch.setattr(minio_service, "MINIO_BUCKET", "test-bucket")

    minio_service.ensure_bucket(fake)

    assert fake.made_buckets == ["test-bucket"]
    assert fake.exists is True


def test_ensure_bucket_reuses_existing_bucket(monkeypatch):
    fake = FakeMinio(exists=True)
    monkeypatch.setattr(minio_service, "MINIO_BUCKET", "test-bucket")

    minio_service.ensure_bucket(fake)

    assert fake.made_buckets == []


def test_ensure_bucket_wraps_connection_failure(monkeypatch):
    fake = FakeMinio()
    fake.exists_error = RuntimeError("connection refused")
    monkeypatch.setattr(minio_service, "MINIO_BUCKET", "test-bucket")

    with pytest.raises(MinIOStorageError, match="Cannot connect to MinIO"):
        minio_service.ensure_bucket(fake)


def test_get_minio_client_requires_secret(monkeypatch):
    monkeypatch.setattr(minio_service, "MINIO_SECRET_KEY", None)

    with pytest.raises(MinIOStorageError, match="MINIO_ROOT_PASSWORD"):
        minio_service.get_minio_client()


def test_upload_file_stores_object(monkeypatch):
    fake = FakeMinio(exists=True)
    monkeypatch.setattr(minio_service, "get_minio_client", lambda: fake)
    monkeypatch.setattr(minio_service, "MINIO_BUCKET", "test-bucket")

    object_name = minio_service.upload_file(io.BytesIO(b"hello"), "scan-1", 5)

    assert object_name == "scan-1.zip"
    stored = fake.put_objects[object_name]
    assert stored["bucket"] == "test-bucket"
    assert stored["data"] == b"hello"
    assert stored["length"] == 5
    assert stored["content_type"] == "application/zip"


def test_upload_file_requires_credentials(monkeypatch):
    monkeypatch.setattr(minio_service, "MINIO_SECRET_KEY", None)

    with pytest.raises(MinIOStorageError, match="MINIO_ROOT_PASSWORD"):
        minio_service.upload_file(io.BytesIO(b"hello"), "scan-1", 5)


def test_upload_file_wraps_connection_failure(monkeypatch):
    fake = FakeMinio(exists=True)
    fake.put_error = RuntimeError("connection refused")
    monkeypatch.setattr(minio_service, "get_minio_client", lambda: fake)
    monkeypatch.setattr(minio_service, "MINIO_BUCKET", "test-bucket")

    with pytest.raises(MinIOStorageError, match="Cannot upload file to MinIO"):
        minio_service.upload_file(io.BytesIO(b"hello"), "scan-1", 5)


def test_download_file_writes_content(monkeypatch, tmp_path):
    fake = FakeMinio(exists=True, data=b"zip-bytes")
    monkeypatch.setattr(minio_service, "get_minio_client", lambda: fake)
    destination = tmp_path / "nested" / "downloaded.zip"

    minio_service.download_file("scan.zip", str(destination))

    assert destination.read_bytes() == b"zip-bytes"
    assert fake.last_response.closed is True
    assert fake.last_response.released is True


def test_download_missing_object_raises(monkeypatch, tmp_path):
    fake = FakeMinio(exists=True)
    fake.get_error = RuntimeError("NoSuchKey")
    monkeypatch.setattr(minio_service, "get_minio_client", lambda: fake)

    with pytest.raises(MinIOStorageError, match="Cannot download object"):
        minio_service.download_file("missing.zip", str(tmp_path / "missing.zip"))


def test_delete_file_removes_object(monkeypatch):
    fake = FakeMinio(exists=True)
    monkeypatch.setattr(minio_service, "get_minio_client", lambda: fake)

    minio_service.delete_file("scan.zip")

    assert fake.removed_objects == ["scan.zip"]


def test_delete_file_wraps_connection_failure(monkeypatch):
    fake = FakeMinio(exists=True)
    fake.remove_error = RuntimeError("connection refused")
    monkeypatch.setattr(minio_service, "get_minio_client", lambda: fake)

    with pytest.raises(MinIOStorageError, match="Cannot delete object"):
        minio_service.delete_file("scan.zip")


def test_minio_integration_upload_download_delete(tmp_path):
    """Integration test against the real test MinIO service."""
    scan_id = str(uuid.uuid4())
    content = b"integration test archive bytes"

    object_name = minio_service.upload_file(
        io.BytesIO(content),
        scan_id,
        len(content),
    )

    destination = tmp_path / "downloaded.zip"
    try:
        minio_service.download_file(object_name, str(destination))
        assert destination.read_bytes() == content
    finally:
        minio_service.delete_file(object_name)

    with pytest.raises(MinIOStorageError):
        minio_service.download_file(object_name, str(tmp_path / "missing.zip"))
