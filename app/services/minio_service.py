import os
from pathlib import Path
from typing import BinaryIO

from dotenv import load_dotenv
from minio import Minio
from minio.error import S3Error

load_dotenv()

MINIO_ENDPOINT = os.getenv("MINIO_ENDPOINT", "localhost:9000")
MINIO_ACCESS_KEY = os.getenv("MINIO_ROOT_USER", "minioadmin")
MINIO_SECRET_KEY = os.getenv("MINIO_ROOT_PASSWORD")
MINIO_BUCKET = os.getenv("MINIO_BUCKET", "security-scanner")
MINIO_SECURE = os.getenv("MINIO_SECURE", "false").lower() == "true"


class MinIOStorageError(Exception):
    """Raised when an operation on MinIO fails."""


def get_minio_client() -> Minio:
    if not MINIO_SECRET_KEY:
        raise MinIOStorageError("MINIO_ROOT_PASSWORD is not configured")

    return Minio(
        MINIO_ENDPOINT,
        access_key=MINIO_ACCESS_KEY,
        secret_key=MINIO_SECRET_KEY,
        secure=MINIO_SECURE,
    )


def ensure_bucket(client: Minio) -> None:
    try:
        if not client.bucket_exists(MINIO_BUCKET):
            client.make_bucket(MINIO_BUCKET)
    except S3Error as exc:
        raise MinIOStorageError(f"Cannot initialize MinIO bucket: {exc}") from exc
    except Exception as exc:
        raise MinIOStorageError(f"Cannot connect to MinIO: {exc}") from exc


def upload_file(
    file_data: BinaryIO,
    scan_id: str,
    file_size: int,
    content_type: str = "application/zip",
) -> str:
    object_name = f"{scan_id}.zip"

    try:
        client = get_minio_client()
        ensure_bucket(client)

        file_data.seek(0)
        client.put_object(
            MINIO_BUCKET,
            object_name,
            file_data,
            file_size,
            content_type=content_type,
        )
        return object_name

    except MinIOStorageError:
        raise
    except Exception as exc:
        raise MinIOStorageError(f"Cannot upload file to MinIO: {exc}") from exc


def download_file(object_name: str, destination: str) -> None:
    response = None
    try:
        client = get_minio_client()
        response = client.get_object(MINIO_BUCKET, object_name)

        destination_path = Path(destination)
        destination_path.parent.mkdir(parents=True, exist_ok=True)

        with destination_path.open("wb") as output:
            for chunk in response.stream(32 * 1024):
                output.write(chunk)

    except Exception as exc:
        raise MinIOStorageError(f"Cannot download object from MinIO: {exc}") from exc
    finally:
        if response is not None:
            response.close()
            response.release_conn()
def delete_file(object_name: str) -> None:
    try:
        client = get_minio_client()
        client.remove_object(MINIO_BUCKET, object_name)

    except Exception as exc:
        raise MinIOStorageError(
            f"Cannot delete object from MinIO: {exc}"
        ) from exc