from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from app.routes.scans import router as scans_router

STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(
    title="Automated Code Security Scanner",
    description="API for code security scanning",
    version="1.0.0",
    telemetry={"logs": False}
)

app.include_router(scans_router)


@app.get("/", include_in_schema=False)
def read_ui():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health_check():
    return {
        "status": "OK",
        "message": "Security Scanner API is running"
    }