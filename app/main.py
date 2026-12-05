from fastapi import FastAPI
from app.routes.scans import router as scans_router

app = FastAPI(
    title="Automated Code Security Scanner",
    description="API for code security scanning",
    version="1.0.0",
    telemetry={"logs": False}
)

app.include_router(scans_router)

@app.get("/health")
def health_check():
    return {
        "status": "OK",
        "message": "Security Scanner API is running"
    }