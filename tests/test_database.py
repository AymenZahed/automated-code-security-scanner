"""Tests for PostgreSQL connectivity, ORM models, relationships, and CRUD operations."""

from contextlib import contextmanager
import uuid

import pytest
from sqlalchemy import create_engine, inspect

import app.database as database_module
from app.database import SessionLocal, check_db_connection, engine
from app.models import Finding, Scan
from app.services.db_service import (
    DatabaseOperationError,
    create_finding,
    create_findings_bulk,
    create_scan,
    delete_scan,
    get_findings_by_scan_id,
    get_scan_by_id,
    update_scan_status,
)


@contextmanager
def managed_db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def test_postgresql_connection_and_schema():
    assert check_db_connection() is True

    inspector = inspect(engine)
    tables = inspector.get_table_names(schema="scanner")
    assert "scans" in tables
    assert "findings" in tables

    scan_columns = {col["name"] for col in inspector.get_columns("scans", schema="scanner")}
    assert scan_columns == {"id", "file_name", "file_path", "status", "created_at"}

    finding_columns = {
        col["name"] for col in inspector.get_columns("findings", schema="scanner")
    }
    assert finding_columns == {
        "id",
        "scan_id",
        "rule_id",
        "severity",
        "message",
        "file_path",
        "line_start",
    }


def test_scan_crud_and_status_updates():
    scan_id = uuid.uuid4()
    minio_object_key = f"scans/{scan_id}.zip"

    with managed_db_session() as db:
        try:
            created = create_scan(
                db,
                file_name="project.zip",
                file_path=minio_object_key,
                scan_id=scan_id,
            )
            assert created.id == scan_id
            assert created.file_name == "project.zip"
            assert created.file_path == minio_object_key
            assert created.status == "PENDING"
            assert created.created_at is not None

            fetched = get_scan_by_id(db, str(scan_id))
            assert fetched is not None
            assert fetched.id == scan_id

            processing = update_scan_status(db, scan_id, "PROCESSING")
            assert processing is not None
            assert processing.status == "PROCESSING"

            completed = update_scan_status(db, scan_id, "COMPLETED")
            assert completed is not None
            assert completed.status == "COMPLETED"

            failed = update_scan_status(db, scan_id, "FAILED")
            assert failed is not None
            assert failed.status == "FAILED"
        finally:
            delete_scan(db, scan_id)


def test_scan_not_found_returns_none():
    unknown_id = uuid.uuid4()
    with managed_db_session() as db:
        assert get_scan_by_id(db, unknown_id) is None
        assert update_scan_status(db, unknown_id, "PROCESSING") is None
        assert get_findings_by_scan_id(db, unknown_id) == []


def test_scan_and_finding_relationship_and_cascade_delete():
    scan_id = uuid.uuid4()
    minio_object_key = f"scans/{scan_id}.zip"

    with managed_db_session() as db:
        try:
            scan = create_scan(
                db,
                file_name="vulnerable_app.zip",
                file_path=minio_object_key,
                scan_id=scan_id,
            )

            single_finding = create_finding(
                db,
                scan_id=scan_id,
                rule_id="B105",
                severity="medium",
                message="Possible hardcoded password string.",
                file_path="app/config.py",
                line_start=12,
            )
            assert isinstance(single_finding, Finding)
            assert single_finding.scan_id == scan_id

            bulk_findings = create_findings_bulk(
                db,
                scan_id=scan_id,
                findings_data=[
                    {
                        "rule_id": "B301",
                        "severity": "high",
                        "message": "Pickle library appears to be in use.",
                        "file_path": "app/loader.py",
                        "line_start": 45,
                    },
                    {
                        "rule_id": "B101",
                        "severity": "low",
                        "message": "Use of assert detected.",
                        "file_path": "app/loader.py",
                        "line_start": 10,
                    },
                ],
            )
            assert len(bulk_findings) == 2

            findings = get_findings_by_scan_id(db, scan_id)
            assert len(findings) == 3
            assert [(f.file_path, f.line_start) for f in findings] == [
                ("app/config.py", 12),
                ("app/loader.py", 10),
                ("app/loader.py", 45),
            ]

            db.refresh(scan)
            assert len(scan.findings) == 3
            assert findings[0].scan.id == scan_id

            assert delete_scan(db, scan_id) is True
            assert get_scan_by_id(db, scan_id) is None
            assert get_findings_by_scan_id(db, scan_id) == []
        finally:
            delete_scan(db, scan_id)


def test_database_validation_and_rollback_on_duplicate_file_path():
    first_scan_id = uuid.uuid4()
    second_scan_id = uuid.uuid4()
    shared_object_key = f"scans/{first_scan_id}.zip"

    with managed_db_session() as db:
        try:
            create_scan(
                db,
                file_name="app.zip",
                file_path=shared_object_key,
                scan_id=first_scan_id,
            )

            with pytest.raises(DatabaseOperationError):
                create_scan(
                    db,
                    file_name="app_duplicate.zip",
                    file_path=shared_object_key,
                    scan_id=second_scan_id,
                )

            # Verify session remains usable after automatic rollback
            assert get_scan_by_id(db, first_scan_id) is not None

            with pytest.raises(ValueError):
                update_scan_status(db, first_scan_id, "INVALID_STATUS")

            normalized_finding = create_finding(
                db,
                scan_id=first_scan_id,
                rule_id="B102",
                severity="HIGH",
                message="Uppercase Bandit severity should normalize to lowercase",
                file_path="main.py",
                line_start=2,
            )
            assert normalized_finding.severity == "high"

            with pytest.raises(ValueError):
                create_finding(
                    db,
                    scan_id=first_scan_id,
                    rule_id="B101",
                    severity="unknown",
                    message="Unsupported severity must be rejected",
                    file_path="main.py",
                    line_start=1,
                )

            with pytest.raises(ValueError):
                create_finding(
                    db,
                    scan_id=first_scan_id,
                    rule_id="B101",
                    severity="low",
                    message="Line start must be > 0",
                    file_path="main.py",
                    line_start=0,
                )
        finally:
            delete_scan(db, first_scan_id)


def test_check_db_connection_returns_false_when_database_unreachable(monkeypatch):
    unreachable_engine = create_engine(
        "postgresql+psycopg://scanner_test:test-db-password@127.0.0.1:59999/scanner_test",
        connect_args={"connect_timeout": 1},
        pool_pre_ping=True,
    )
    monkeypatch.setattr(database_module, "engine", unreachable_engine)

    try:
        assert check_db_connection() is False
    finally:
        unreachable_engine.dispose()
