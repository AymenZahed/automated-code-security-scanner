
import json
import logging
import os
import socket
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile

from pathlib import Path

import redis
from sqlalchemy.exc import SQLAlchemyError

from app.database import SessionLocal
from app.models import Finding, Scan, VALID_FINDING_SEVERITIES
from app.services.minio_service import download_file
from app.services.redis_service import GROUP_NAME, QUEUE_NAME, get_redis_client


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)

CONSUMER_NAME = f"{socket.gethostname()}-{os.getpid()}"

# Retry configuration
MAX_RETRIES = 3
DLQ_NAME = "scan_jobs_dlq"

# Recover jobs pending for at least 60 10 minutes (600,000 ms)
PENDING_MIN_IDLE_TIME = 600000

# ZIP extraction resource limits
MAX_ZIP_FILES = int(os.getenv("MAX_ZIP_FILES", "1000"))
MAX_UNCOMPRESSED_BYTES = int(
    os.getenv("MAX_UNCOMPRESSED_BYTES", str(500 * 1024 * 1024))
)


def extract_zip(zip_path, extract_dir):
    root = Path(extract_dir).resolve()

    with zipfile.ZipFile(zip_path) as archive:
        members = archive.infolist()

        if len(members) > MAX_ZIP_FILES:
            raise ValueError(
                f"Archive contains too many files (limit: {MAX_ZIP_FILES})"
            )

        total_uncompressed = sum(member.file_size for member in members)
        if total_uncompressed > MAX_UNCOMPRESSED_BYTES:
            raise ValueError(
                "Archive expands beyond the allowed uncompressed size"
            )

        for member in members:
            target = (root / member.filename).resolve()

            if target != root and root not in target.parents:
                raise ValueError(
                    "Archive contains an invalid file path"
                )

        archive.extractall(root)


def run_bandit(directory):
    result = subprocess.run(
        [sys.executable, "-m", "bandit", "-r", str(directory), "-f", "json"],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )

    if result.returncode not in (0, 1):
        raise RuntimeError(
            result.stderr or "Bandit execution failed"
        )

    report = json.loads(result.stdout or "{}")

    return report.get("results", [])


def process_scan(scan_id, object_name):
    scan_uuid = uuid.UUID(scan_id)
    db = SessionLocal()

    try:
        scan = db.query(Scan).filter(
            Scan.id == scan_uuid
        ).first()

        if scan is None:
            raise ValueError(
                f"Scan {scan_id} not found"
            )

        scan.status = "PROCESSING"
        db.commit()

        with tempfile.TemporaryDirectory() as temp:
            zip_path = Path(temp) / "source.zip"
            source_dir = Path(temp) / "source"
            source_dir.mkdir()

            download_file(
                object_name,
                str(zip_path),
            )

            extract_zip(
                zip_path,
                source_dir,
            )

            results = run_bandit(source_dir)

        # Remove previous findings to avoid duplicates
        # when the same scan is processed again.
        db.query(Finding).filter(
            Finding.scan_id == scan_uuid
        ).delete(synchronize_session=False)

        for item in results:
            severity = str(item.get("issue_severity") or "low").strip().lower()
            if severity not in VALID_FINDING_SEVERITIES:
                severity = "low"

            db.add(
                Finding(
                    scan_id=scan_uuid,
                    rule_id=item["test_id"],
                    severity=severity,
                    message=item["issue_text"],
                    file_path=item["filename"],
                    line_start=item["line_number"],
                )
            )

        scan.status = "COMPLETED"
        db.commit()

        logging.info(
            "Scan %s completed: %s findings",
            scan_id,
            len(results),
        )

    except Exception:
        db.rollback()

        # Keep the scan available for retry.
        # The final FAILED status is set only after
        # all retry attempts have been exhausted.
        logging.exception(
            "Scan %s processing failed",
            scan_id,
        )

        raise

    finally:
        db.close()


def mark_scan_failed(scan_id):
    scan_uuid = uuid.UUID(scan_id)
    db = SessionLocal()

    try:
        scan = db.query(Scan).filter(
            Scan.id == scan_uuid
        ).first()

        if scan:
            scan.status = "FAILED"
            db.commit()

            logging.error(
                "Scan %s marked as FAILED after all retries",
                scan_id,
            )

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


def handle_failed_job(client, message_id, data, error):
    """
    Retry failed jobs up to MAX_RETRIES times.
    Move permanently failed jobs to the DLQ.
    """

    attempts = int(data.get("attempts", "0"))

    if attempts < MAX_RETRIES:
        next_attempt = attempts + 1

        pipe = client.pipeline(transaction=True)

        pipe.xadd(
            QUEUE_NAME,
            {
                "scan_id": data["scan_id"],
                "object_name": data["object_name"],
                "attempts": str(next_attempt),
            },
        )

        pipe.xack(
            QUEUE_NAME,
            GROUP_NAME,
            message_id,
        )

        pipe.execute()

        logging.warning(
            "Job %s scheduled for retry %s/%s",
            message_id,
            next_attempt,
            MAX_RETRIES,
        )

    else:
        pipe = client.pipeline(transaction=True)

        pipe.xadd(
            DLQ_NAME,
            {
                "scan_id": data["scan_id"],
                "object_name": data["object_name"],
                "attempts": str(attempts),
                "error": str(error)[:1000],
                "failed_at": str(time.time()),
            },
        )

        pipe.xack(
            QUEUE_NAME,
            GROUP_NAME,
            message_id,
        )

        pipe.execute()

        # Mark scan as FAILED only after
        # successful transfer to the DLQ.
        mark_scan_failed(data["scan_id"])

        logging.error(
            "Job %s moved to DLQ after %s retries",
            message_id,
            MAX_RETRIES,
        )


def main():
    client = get_redis_client()

    try:
        while True:
            try:
                # Create consumer group if it does not exist.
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

                logging.info(
                    "Worker started. Waiting for scan jobs..."
                )

                while True:

                    # First, recover abandoned pending jobs.
                    claimed = client.xautoclaim(
                        QUEUE_NAME,
                        GROUP_NAME,
                        CONSUMER_NAME,
                        min_idle_time=PENDING_MIN_IDLE_TIME,
                        start_id="0-0",
                        count=1,
                    )

                    messages = []

                    if claimed[1]:
                        messages = [
                            (QUEUE_NAME, claimed[1])
                        ]

                    else:
                        # If no pending job is available,
                        # read a new job from the stream.
                        messages = client.xreadgroup(
                            GROUP_NAME,
                            CONSUMER_NAME,
                            {QUEUE_NAME: ">"},
                            count=1,
                            block=5000,
                        )

                    for _, entries in messages:
                        for message_id, data in entries:
                            if (
                                not isinstance(data, dict)
                                or not data.get("scan_id")
                                or not data.get("object_name")
                            ):
                                logging.error(
                                    "Malformed or empty job %s; acknowledging to prevent pending deadlock",
                                    message_id,
                                )
                                client.xack(QUEUE_NAME, GROUP_NAME, message_id)
                                continue

                            try:
                                process_scan(
                                    data["scan_id"],
                                    data["object_name"],
                                )

                                # Acknowledge only after success.
                                client.xack(
                                    QUEUE_NAME,
                                    GROUP_NAME,
                                    message_id,
                                )

                                logging.info(
                                    "Job %s processed and acknowledged",
                                    message_id,
                                )

                            except Exception as exc:
                                logging.exception(
                                    "Job failed: %s",
                                    message_id,
                                )

                                # Retry or move to DLQ.
                                handle_failed_job(
                                    client,
                                    message_id,
                                    data,
                                    exc,
                                )

            except redis.RedisError:
                logging.exception(
                    "Redis connection/read error. "
                    "Retrying in 5 seconds..."
                )
                try:
                    client.close()
                except Exception:
                    pass

                time.sleep(5)
                client = get_redis_client()

    finally:
        client.close()


if __name__ == "__main__":
    main()
