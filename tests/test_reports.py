
"""Tests for JSON and PDF security scan reports."""

import uuid

import pytest

from app.database import SessionLocal
from app.models import Scan, Finding


def create_scan(status="COMPLETED", with_findings=True):
    """Create a scan and optionally attach a finding."""
    db = SessionLocal()

    try:
        scan = Scan(
            file_name="test_project.zip",
            file_path=f"test-reports/{uuid.uuid4()}.zip",
            status=status,
        )

        db.add(scan)
        db.flush()

        if with_findings:
            finding = Finding(
                scan_id=scan.id,
                rule_id="B101",
                severity="high",
                message="Use of assert detected.",
                file_path="src/main.py",
                line_start=10,
            )
            db.add(finding)

        db.commit()
        db.refresh(scan)

        return scan.id

    finally:
        db.close()


def delete_scan(scan_id):
    """Delete a test scan and its associated findings."""
    db = SessionLocal()

    try:
        scan = db.query(Scan).filter(Scan.id == scan_id).first()

        if scan:
            db.delete(scan)
            db.commit()

    finally:
        db.close()


def test_download_json_report(client):
    scan_id = create_scan()

    try:
        response = client.get(f"/scans/{scan_id}/report/json")

        assert response.status_code == 200
        assert response.headers["content-type"].startswith(
            "application/json"
        )
        assert "attachment" in response.headers["content-disposition"]

        report = response.json()

        assert report["scan_id"] == str(scan_id)
        assert report["filename"] == "test_project.zip"
        assert report["status"] == "COMPLETED"
        assert report["total_findings"] == 1

        finding = report["findings"][0]

        assert finding["rule_id"] == "B101"
        assert finding["severity"] == "high"
        assert finding["message"] == "Use of assert detected."
        assert finding["file_path"] == "src/main.py"
        assert finding["line_number"] == 10

    finally:
        delete_scan(scan_id)


def test_download_pdf_report(client):
    scan_id = create_scan()

    try:
        response = client.get(f"/scans/{scan_id}/report/pdf")

        assert response.status_code == 200
        assert response.headers["content-type"].startswith(
            "application/pdf"
        )
        assert "attachment" in response.headers["content-disposition"]
        assert response.content.startswith(b"%PDF-")

    finally:
        delete_scan(scan_id)


def test_download_empty_json_report(client):
    scan_id = create_scan(with_findings=False)

    try:
        response = client.get(f"/scans/{scan_id}/report/json")

        assert response.status_code == 200

        report = response.json()

        assert report["total_findings"] == 0
        assert report["findings"] == []

    finally:
        delete_scan(scan_id)


def test_download_empty_pdf_report(client):
    scan_id = create_scan(with_findings=False)

    try:
        response = client.get(f"/scans/{scan_id}/report/pdf")

        assert response.status_code == 200
        assert response.content.startswith(b"%PDF-")

    finally:
        delete_scan(scan_id)


@pytest.mark.parametrize(
    "endpoint",
    ["json", "pdf"],
)
def test_report_for_unknown_scan_returns_404(client, endpoint):
    unknown_scan_id = uuid.uuid4()

    response = client.get(
        f"/scans/{unknown_scan_id}/report/{endpoint}"
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Scan not found"


@pytest.mark.parametrize(
    "endpoint",
    ["json", "pdf"],
)
def test_report_for_incomplete_scan_returns_409(client, endpoint):
    scan_id = create_scan(status="PENDING")

    try:
        response = client.get(
            f"/scans/{scan_id}/report/{endpoint}"
        )

        assert response.status_code == 409
        assert response.json()["detail"] == (
            "Report is only available for completed scans"
        )

    finally:
        delete_scan(scan_id)


@pytest.mark.parametrize(
    "endpoint",
    ["json", "pdf"],
)
def test_report_with_invalid_uuid_returns_422(client, endpoint):
    response = client.get(
        f"/scans/not-a-valid-uuid/report/{endpoint}"
    )

    assert response.status_code == 422

def test_download_pdf_report_with_special_characters(client):
    """Ensure special characters in findings do not break PDF generation."""

    scan_id = create_scan()

    try:
        db = SessionLocal()

        try:
            finding = db.query(Finding).filter(
                Finding.scan_id == scan_id
            ).first()

            finding.message = (
                "Potential issue: <script> & unsafe > content"
            )
            finding.file_path = "src/<module>/main.py"

            db.commit()

        finally:
            db.close()

        response = client.get(
            f"/scans/{scan_id}/report/pdf"
        )

        assert response.status_code == 200
        assert response.headers["content-type"].startswith(
            "application/pdf"
        )
        assert response.content.startswith(b"%PDF-")

    finally:
        delete_scan(scan_id)
