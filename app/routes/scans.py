import os
import zipfile
from io import BytesIO
from uuid import uuid4, UUID

from fastapi import APIRouter, UploadFile, File, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import Scan, Finding
from app.services.minio_service import (
    upload_file,
    delete_file,
    MinIOStorageError,
)
from app.services.redis_service import enqueue_scan
from app.services.report_service import (
    generate_json_report,
    generate_pdf_report,
)

from app.services.redis_service import enqueue_scan


router = APIRouter(
    prefix="/scans",
    tags=["Scans"]
)

try:
    MAX_UPLOAD_SIZE_MB = int(os.getenv("MAX_UPLOAD_SIZE_MB", "20"))
except ValueError:
    MAX_UPLOAD_SIZE_MB = 20

MAX_FILE_SIZE = MAX_UPLOAD_SIZE_MB * 1024 * 1024


# ==========================================
# 1. Upload a ZIP project
# ==========================================

@router.post("/upload", status_code=202)
async def upload_project(file: UploadFile = File(...)):

    # Check file extension
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(
            status_code=400,
            detail="Only ZIP files are accepted"
        )

    # Read file with size limit
    content = await file.read(MAX_FILE_SIZE + 1)

    if not content:
        raise HTTPException(
            status_code=400,
            detail="Empty file"
        )

    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=413,
            detail=f"File too large. Maximum size is {MAX_UPLOAD_SIZE_MB} MB"
        )

    # Validate ZIP archive
    if not zipfile.is_zipfile(BytesIO(content)):
        raise HTTPException(
            status_code=400,
            detail="Invalid ZIP archive"
        )

    # Generate unique scan ID
    scan_id = uuid4()
    object_name = f"{scan_id}.zip"

    db: Session = SessionLocal()

    stored_in_minio = False
    scan_created = False

    try:
        # 1. Upload ZIP to MinIO
        upload_file(
            BytesIO(content),
            str(scan_id),
            len(content)
        )
        stored_in_minio = True

        # 2. Create scan record in PostgreSQL
        scan = Scan(
            id=scan_id,
            file_name=file.filename,
            file_path=object_name,
            status="PENDING"
        )

        db.add(scan)
        db.commit()
        scan_created = True

        # 3. Send job to Redis
        enqueue_scan(str(scan_id), object_name)

        return {
            "scan_id": str(scan_id),
            "filename": file.filename,
            "status": "PENDING",
            "message": "Project uploaded successfully"
        }

    except MinIOStorageError as exc:
        db.rollback()

        # Clean up MinIO if the upload completed
        if stored_in_minio:
            try:
                delete_file(object_name)
            except MinIOStorageError as cleanup_error:
                print(f"MinIO cleanup failed: {cleanup_error}")

        raise HTTPException(
            status_code=503,
            detail="MinIO storage error"
        ) from exc

    except Exception as exc:
        db.rollback()

        # Remove PostgreSQL record if it was created
        if scan_created:
            try:
                db.query(Scan).filter(
                    Scan.id == scan_id
                ).delete()
                db.commit()
            except Exception as cleanup_error:
                db.rollback()
                print(f"Database cleanup failed: {cleanup_error}")

        # Remove ZIP object from MinIO
        if stored_in_minio:
            try:
                delete_file(object_name)
            except MinIOStorageError as cleanup_error:
                print(f"MinIO cleanup failed: {cleanup_error}")

        raise HTTPException(
            status_code=503,
            detail="Unable to process the upload"
        ) from exc

    finally:
        db.close()


# ==========================================
# 2. Get scan information
# ==========================================

@router.get("/{scan_id}")
def get_scan(scan_id: UUID):

    db: Session = SessionLocal()

    try:
        scan = db.query(Scan).filter(
            Scan.id == scan_id
        ).first()

        if not scan:
            raise HTTPException(
                status_code=404,
                detail="Scan not found"
            )

        return {
            "scan_id": str(scan.id),
            "filename": scan.file_name,
            "file_path": scan.file_path,
            "status": scan.status,
            "created_at": scan.created_at
        }

    finally:
        db.close()


# ==========================================
# 3. Get scan findings
# ==========================================

@router.get("/{scan_id}/findings")
def get_scan_findings(scan_id: UUID):

    db: Session = SessionLocal()

    try:
        scan = db.query(Scan).filter(
            Scan.id == scan_id
        ).first()

        if not scan:
            raise HTTPException(
                status_code=404,
                detail="Scan not found"
            )

        findings = db.query(Finding).filter(
            Finding.scan_id == scan_id
        ).all()

        return {
            "scan_id": str(scan.id),
            "total_findings": len(findings),
            "findings": [
                {
                    "id": str(f.id),
                    "rule_id": f.rule_id,
                    "severity": f.severity,
                    "message": f.message,
                    "file_path": f.file_path,
                    "line_start": f.line_start
                }
                for f in findings
            ]
        }

    finally:
        db.close()

# ==========================================
# 4. Download JSON report
# ==========================================

@router.get("/{scan_id}/report/json")
def download_json_report(scan_id: UUID):

    db: Session = SessionLocal()

    try:
        scan = db.query(Scan).filter(
            Scan.id == scan_id
        ).first()

        if not scan:
            raise HTTPException(
                status_code=404,
                detail="Scan not found"
            )

        if scan.status != "COMPLETED":
            raise HTTPException(
                status_code=409,
                detail="Report is only available for completed scans"
            )

        findings = db.query(Finding).filter(
            Finding.scan_id == scan_id
        ).all()

        report = generate_json_report(scan, findings)

        return Response(
            content=report,
            media_type="application/json",
            headers={
                "Content-Disposition":
                    f'attachment; filename="scan-{scan_id}-report.json"'
            }
        )

    finally:
        db.close()


# ==========================================
# 5. Download PDF report
# ==========================================

@router.get("/{scan_id}/report/pdf")
def download_pdf_report(scan_id: UUID):

    db: Session = SessionLocal()

    try:
        scan = db.query(Scan).filter(
            Scan.id == scan_id
        ).first()

        if not scan:
            raise HTTPException(
                status_code=404,
                detail="Scan not found"
            )

        if scan.status != "COMPLETED":
            raise HTTPException(
                status_code=409,
                detail="Report is only available for completed scans"
            )

        findings = db.query(Finding).filter(
            Finding.scan_id == scan_id
        ).all()

        report = generate_pdf_report(scan, findings)

        return Response(
            content=report,
            media_type="application/pdf",
            headers={
                "Content-Disposition":
                    f'attachment; filename="scan-{scan_id}-report.pdf"'
            }
        )

    finally:
        db.close()
