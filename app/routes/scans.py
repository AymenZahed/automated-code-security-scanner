
from fastapi import APIRouter, UploadFile, File, HTTPException
from uuid import uuid4
from io import BytesIO
import zipfile

from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import Scan
from app.services.minio_service import (
    upload_file,
    MinIOStorageError,
)
from app.services.redis_service import enqueue_scan


router = APIRouter(
    prefix="/scans",
    tags=["Scans"]
)

MAX_FILE_SIZE = 20 * 1024 * 1024  # 20 MB


@router.post("/upload", status_code=202)
async def upload_project(file: UploadFile = File(...)):

    # 1. Vérifier l'extension
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(
            status_code=400,
            detail="Only ZIP files are accepted"
        )

    # 2. Lire le fichier avec une limite de taille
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

    # 3. Vérifier que le fichier est un ZIP valide
    if not zipfile.is_zipfile(BytesIO(content)):
        raise HTTPException(
            status_code=400,
            detail="Invalid ZIP archive"
        )

    # 4. Générer un identifiant unique
    scan_id = uuid4()
    object_name = f"{scan_id}.zip"

    db: Session = SessionLocal()
    stored_in_minio = False
    scan_created = False

    try:
        # 5. Envoyer le ZIP vers MinIO
        upload_file(
            BytesIO(content),
            str(scan_id),
            len(content)
        )
        stored_in_minio = True

        # 6. Enregistrer les informations dans PostgreSQL
        scan = Scan(
            id=scan_id,
            file_name=file.filename,
            file_path=object_name,
            status="PENDING"
        )

        db.add(scan)
        db.commit()
        scan_created = True

        # 7. Envoyer le travail dans Redis
        enqueue_scan(str(scan_id), object_name)

        # 8. Retourner la réponse
        return {
            "scan_id": str(scan_id),
            "filename": file.filename,
            "status": "PENDING",
            "message": "Project uploaded successfully"
        }

    except MinIOStorageError as exc:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail=f"Storage error: {exc}"
        ) from exc

    except Exception as exc:
        db.rollback()

        # Éviter de laisser un scan sans tâche Redis
        if scan_created:
            try:
                db.query(Scan).filter(
                    Scan.id == scan_id
                ).delete()
                db.commit()
            except Exception:
                db.rollback()

        raise HTTPException(
            status_code=503,
            detail="Unable to process the upload"
        ) from exc

    finally:
        db.close()
