
import io
import zipfile

from fastapi.testclient import TestClient
from app.main import app


def create_valid_zip(payload_size=1024):
    """
    Create a valid ZIP archive.

    ZIP_STORED disables compression so that
    file-size tests measure the actual ZIP size.
    """

    buffer = io.BytesIO()

    payload = bytes(range(256)) * (
        (payload_size + 255) // 256
    )
    payload = payload[:payload_size]

    with zipfile.ZipFile(
        buffer,
        "w",
        compression=zipfile.ZIP_STORED
    ) as archive:
        archive.writestr("hello.py", payload)

    return buffer.getvalue()


def test_health(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "OK"


def test_upload_non_zip(client):
    response = client.post(
        "/scans/upload",
        files={
            "file": ("test.txt", b"hello", "text/plain")
        }
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Only ZIP files are accepted"


def create_valid_zip():
    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("hello.py", "print('Hello World')")

    return buffer.getvalue()


def test_upload_valid_zip(client):
    response = client.post(
        "/scans/upload",
        files={
            "file": (
                "project.zip",
                create_valid_zip(),
                "application/zip"
            )
        }
    )

    assert response.status_code == 202
    assert response.json()["status"] == "PENDING"
    assert "scan_id" in response.json()


def test_upload_fake_zip(client):
    response = client.post(
        "/scans/upload",
        files={
            "file": (
                "fake.zip",
                b"This is not a ZIP file",
                "application/zip"
            )
        }
    )

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "Invalid ZIP archive"
    )


def test_upload_empty_file(client):
    response = client.post(
        "/scans/upload",
        files={
            "file": (
                "empty.zip",
                b"",
                "application/zip"
            )
        }
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Empty file"


def test_upload_file_under_limit():
    content = create_valid_zip()

    # Créer un ZIP valide de 19 Mo
    buffer = io.BytesIO(content)

    with zipfile.ZipFile(buffer, "a") as z:
        z.writestr(
            "large_file.txt",
            b"A" * (19 * 1024 * 1024)
        )

    response = client.post(
        "/scans/upload",
        files={
            "file": (
                "project_19mb.zip",
                content,
                "application/zip"
            )
        }
    )

    assert response.status_code == 202
    assert response.json()["status"] == "PENDING"


def test_upload_file_over_limit():
    content = create_valid_zip()

    # Créer un ZIP valide de plus de 20 Mo
    buffer = io.BytesIO(content)

    with zipfile.ZipFile(buffer, "a") as z:
        z.writestr(
            "large_file.txt",
            b"A" * (21 * 1024 * 1024)
        )

    response = client.post(
        "/scans/upload",
        files={
            "file": (
                "project_21mb.zip",
                content,
                "application/zip"
            )
        }
    )

    assert response.status_code == 413
