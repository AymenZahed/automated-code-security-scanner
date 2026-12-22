"""PostgreSQL CRUD and transaction helpers for Scan and Finding models."""

from typing import Any, Mapping, Sequence
from uuid import UUID
import uuid

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.finding import Finding, VALID_FINDING_SEVERITIES
from app.models.scan import Scan, VALID_SCAN_STATUSES


class DatabaseOperationError(Exception):
    """Raised when a PostgreSQL operation fails."""


def _parse_uuid(value: UUID | str, field_name: str = "scan_id") -> UUID:
    """Validate and convert a UUID or UUID string into a UUID object."""
    if isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError(f"Invalid {field_name}: {value!r}") from exc


def _validate_non_empty_text(value: str, field_name: str, max_length: int) -> str:
    """Ensure a text field is non-empty after stripping and within max_length."""
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")
    trimmed = value.strip()
    if not trimmed or len(trimmed) > max_length:
        raise ValueError(
            f"{field_name} must be between 1 and {max_length} non-whitespace characters"
        )
    return trimmed


def _validate_finding_fields(
    rule_id: str,
    severity: str,
    message: str,
    file_path: str,
    line_start: int,
) -> tuple[str, str, str, str, int]:
    """Validate Finding attributes against scanner.findings constraints."""
    clean_rule_id = _validate_non_empty_text(rule_id, "rule_id", 255)
    if not isinstance(severity, str):
        raise ValueError("severity must be a string")
    clean_severity = severity.strip().lower()
    if clean_severity not in VALID_FINDING_SEVERITIES:
        raise ValueError(
            f"Invalid severity {severity!r}. Must be one of {VALID_FINDING_SEVERITIES}"
        )
    clean_message = _validate_non_empty_text(message, "message", 5000)
    clean_file_path = _validate_non_empty_text(file_path, "file_path", 2048)
    if not isinstance(line_start, int) or isinstance(line_start, bool) or line_start <= 0:
        raise ValueError("line_start must be a positive integer (> 0)")
    return clean_rule_id, clean_severity, clean_message, clean_file_path, line_start


def create_scan(
    db: Session,
    file_name: str,
    file_path: str,
    scan_id: UUID | str | None = None,
    status: str = "PENDING",
) -> Scan:
    """Create and persist a new Scan record in PostgreSQL."""
    clean_file_name = _validate_non_empty_text(file_name, "file_name", 255)
    clean_file_path = _validate_non_empty_text(file_path, "file_path", 1024)
    if status not in VALID_SCAN_STATUSES:
        raise ValueError(
            f"Invalid status {status!r}. Must be one of {VALID_SCAN_STATUSES}"
        )
    parsed_id = _parse_uuid(scan_id, "scan_id") if scan_id is not None else uuid.uuid4()

    scan = Scan(
        id=parsed_id,
        file_name=clean_file_name,
        file_path=clean_file_path,
        status=status,
    )
    try:
        db.add(scan)
        db.commit()
        db.refresh(scan)
        return scan
    except SQLAlchemyError as exc:
        db.rollback()
        raise DatabaseOperationError(f"Failed to create scan {parsed_id}: {exc}") from exc


def get_scan_by_id(db: Session, scan_id: UUID | str) -> Scan | None:
    """Retrieve a Scan record by its UUID, or return None if not found."""
    parsed_id = _parse_uuid(scan_id, "scan_id")
    try:
        return db.query(Scan).filter(Scan.id == parsed_id).first()
    except SQLAlchemyError as exc:
        raise DatabaseOperationError(
            f"Failed to retrieve scan {parsed_id}: {exc}"
        ) from exc


def update_scan_status(
    db: Session,
    scan_id: UUID | str,
    status: str,
) -> Scan | None:
    """Update the status of an existing Scan record, returning None if missing."""
    if status not in VALID_SCAN_STATUSES:
        raise ValueError(
            f"Invalid status {status!r}. Must be one of {VALID_SCAN_STATUSES}"
        )
    parsed_id = _parse_uuid(scan_id, "scan_id")

    try:
        scan = db.query(Scan).filter(Scan.id == parsed_id).first()
        if scan is None:
            return None
        scan.status = status
        db.commit()
        db.refresh(scan)
        return scan
    except SQLAlchemyError as exc:
        db.rollback()
        raise DatabaseOperationError(
            f"Failed to update status for scan {parsed_id}: {exc}"
        ) from exc


def create_finding(
    db: Session,
    scan_id: UUID | str,
    rule_id: str,
    severity: str,
    message: str,
    file_path: str,
    line_start: int,
) -> Finding:
    """Insert a single security finding associated with a scan."""
    parsed_scan_id = _parse_uuid(scan_id, "scan_id")
    clean_rule_id, clean_severity, clean_message, clean_file_path, valid_line = (
        _validate_finding_fields(rule_id, severity, message, file_path, line_start)
    )

    finding = Finding(
        scan_id=parsed_scan_id,
        rule_id=clean_rule_id,
        severity=clean_severity,
        message=clean_message,
        file_path=clean_file_path,
        line_start=valid_line,
    )
    try:
        db.add(finding)
        db.commit()
        db.refresh(finding)
        return finding
    except SQLAlchemyError as exc:
        db.rollback()
        raise DatabaseOperationError(
            f"Failed to create finding for scan {parsed_scan_id}: {exc}"
        ) from exc


def create_findings_bulk(
    db: Session,
    scan_id: UUID | str,
    findings_data: Sequence[Mapping[str, Any]],
) -> list[Finding]:
    """Insert multiple security findings for a scan in a single transaction."""
    parsed_scan_id = _parse_uuid(scan_id, "scan_id")
    if not findings_data:
        return []

    findings: list[Finding] = []
    for item in findings_data:
        clean_rule_id, clean_severity, clean_message, clean_file_path, valid_line = (
            _validate_finding_fields(
                rule_id=item["rule_id"],
                severity=item["severity"],
                message=item["message"],
                file_path=item["file_path"],
                line_start=item["line_start"],
            )
        )
        findings.append(
            Finding(
                scan_id=parsed_scan_id,
                rule_id=clean_rule_id,
                severity=clean_severity,
                message=clean_message,
                file_path=clean_file_path,
                line_start=valid_line,
            )
        )

    try:
        db.add_all(findings)
        db.commit()
        for finding in findings:
            db.refresh(finding)
        return findings
    except SQLAlchemyError as exc:
        db.rollback()
        raise DatabaseOperationError(
            f"Failed to bulk insert findings for scan {parsed_scan_id}: {exc}"
        ) from exc


def get_findings_by_scan_id(db: Session, scan_id: UUID | str) -> list[Finding]:
    """Retrieve all findings associated with a scan, ordered deterministically."""
    parsed_scan_id = _parse_uuid(scan_id, "scan_id")
    try:
        return (
            db.query(Finding)
            .filter(Finding.scan_id == parsed_scan_id)
            .order_by(Finding.file_path.asc(), Finding.line_start.asc(), Finding.id.asc())
            .all()
        )
    except SQLAlchemyError as exc:
        raise DatabaseOperationError(
            f"Failed to retrieve findings for scan {parsed_scan_id}: {exc}"
        ) from exc


def delete_scan(db: Session, scan_id: UUID | str) -> bool:
    """Delete a scan (and cascade-delete its findings). Returns True if deleted."""
    parsed_id = _parse_uuid(scan_id, "scan_id")
    try:
        scan = db.query(Scan).filter(Scan.id == parsed_id).first()
        if scan is None:
            return False
        db.delete(scan)
        db.commit()
        return True
    except SQLAlchemyError as exc:
        db.rollback()
        raise DatabaseOperationError(
            f"Failed to delete scan {parsed_id}: {exc}"
        ) from exc
