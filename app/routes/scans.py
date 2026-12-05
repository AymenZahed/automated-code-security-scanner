
from fastapi import APIRouter, UploadFile, File, HTTPException
from pathlib import Path
from uuid import uuid4
import zipfile

router = APIRouter(
    prefix="/scans",
    tags=["Scans"]
)

UPLOAD_DIR = Path("uploads")
UPLOAD_DIR.mkdir(exist_ok=True)

MAX_FILE_SIZE = 20 * 1024 * 1024  # 20 MB


@router.post("/upload")
async def upload_project(file: UploadFile = File(...)):

    # 1. Verify file extension
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(
            status_code=400,
            detail="Only ZIP files are accepted"
        )

    # 2. Read file with a size limit
    content = await file.read(MAX_FILE_SIZE + 1)

    if not content:
        raise HTTPException(
            status_code=400,
            detail="Empty file"
        )

    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=413,
            detail="File too large. Maximum size is 20 MB"
        )

    # 3. Generate a unique scan ID
    scan_id = str(uuid4())

    file_path = UPLOAD_DIR / f"{scan_id}.zip"

    # 4. Save the ZIP file temporarily
    file_path.write_bytes(content)

    # 5. Verify that the file is a valid ZIP archive
    if not zipfile.is_zipfile(file_path):
        file_path.unlink()
        raise HTTPException(
            status_code=400,
            detail="Invalid ZIP archive"
        )

    # 6. Return scan information
    return {
        "scan_id": scan_id,
        "status": "PENDING",
        "message": "Project uploaded successfully"
    }
