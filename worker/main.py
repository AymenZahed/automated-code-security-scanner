import json
import logging
import os
import socket
import subprocess
import tempfile
import time
import uuid
import zipfile

from pathlib import Path

import redis
from sqlalchemy.exc import SQLAlchemyError

from app.database import SessionLocal
from app.models import Scan, Finding
from app.services.minio_service import download_file
from app.services.redis_service import get_redis_client, QUEUE_NAME


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)

GROUP_NAME = "scan_workers"
CONSUMER_NAME = f"{socket.gethostname()}-{os.getpid()}"


def extract_zip(zip_path, extract_dir):
    root = Path(extract_dir).resolve()

    with zipfile.ZipFile(zip_path) as archive:
        for member in archive.infolist():
            target = (root / member.filename).resolve()

            if target != root and root not in target.parents:
                raise ValueError("Archive contains an invalid file path")

        archive.extractall(root)


def run_bandit(directory):
    result = subprocess.run(
        ["bandit", "-r", str(directory), "-f", "json"],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )

    if result.returncode not in (0, 1):
        raise RuntimeError(result.stderr or "Bandit execution failed")

    report = json.loads(result.stdout or "{}")
    return report.get("results", [])


def process_scan(scan_id, object_name):
    scan_uuid = uuid.UUID(scan_id)
    db = SessionLocal()

    try:
        scan = db.query(Scan).filter(Scan.id == scan_uuid).first()

        if scan is None:
            raise ValueError(f"Scan {scan_id} not found")

        scan.status = "PROCESSING"
        db.commit()

        with tempfile.TemporaryDirectory() as temp:
            zip_path = Path(temp) / "source.zip"
            source_dir = Path(temp) / "source"
            source_dir.mkdir()

            download_file(object_name, str(zip_path))
            extract_zip(zip_path, source_dir)

            results = run_bandit(source_dir)

            for item in results:
                severity = item["issue_severity"].lower()

                db.add(Finding(
                    scan_id=scan_uuid,
                    rule_id=item["test_id"],
                    severity=severity,
                    message=item["issue_text"],
                    file_path=item["filename"],
                    line_start=item["line_number"],
                ))

        scan.status = "COMPLETED"
        db.commit()

        logging.info(
            "Scan %s completed: %s findings",
            scan_id,
            len(results),
        )

    except Exception:
        db.rollback()

        try:
            scan = db.query(Scan).filter(Scan.id == scan_uuid).first()
            if scan:
                scan.status = "FAILED"
                db.commit()
        except SQLAlchemyError:
            db.rollback()

        logging.exception("Scan %s failed", scan_id)
        raise

    finally:
        db.close()


def main():
    client = get_redis_client()

    try:
        while True:
            try:
                try:
                    client.xgroup_create(
                        QUEUE_NAME,
                        GROUP_NAME,
                        id="0",
                        mkstream=True,
                    )
                except redis.exceptions.ResponseError as exc:
                    if "BUSYGROUP" not in str(exc):
                        raise

                logging.info("Worker started. Waiting for scan jobs...")

                while True:
                    messages = client.xreadgroup(
                        GROUP_NAME,
                        CONSUMER_NAME,
                        {QUEUE_NAME: ">"},
                        count=1,
                        block=5000,
                    )

                    for _, entries in messages:
                        for message_id, data in entries:
                            try:
                                process_scan(
                                    data["scan_id"],
                                    data["object_name"],
                                )

                                logging.info(
                                    "Job %s acknowledged",
                                    message_id,
                                )

                            except Exception:
                                logging.exception(
                                    "Job failed: %s",
                                    message_id,
                                )

                            finally:
                                client.xack(
                                    QUEUE_NAME,
                                    GROUP_NAME,
                                    message_id,
                                )

            except redis.RedisError:
                logging.exception(
                    "Redis connection/read error. Retrying in 5 seconds..."
                )
                time.sleep(5)

    finally:
        client.close()


if __name__ == "__main__":
    main()