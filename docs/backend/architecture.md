
# Backend Architecture

## 1. Overview

The backend of the Automated Code Security Scanner
is developed using Python and FastAPI.

Its main responsibility is to receive source code
archives and manage scan requests.

## 2. Main Components

- FastAPI: Provides REST API endpoints.
- PostgreSQL: Stores scan information and findings.
- Redis: Supports background task processing.
- Worker: Executes security scanning tasks.

## 3. API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | /health | Check API status |
| POST | /scans/upload | Upload a ZIP project |

## 4. Scan Workflow

1. User uploads a ZIP archive.
2. API validates the uploaded file.
3. API stores the archive.
4. API generates a scan ID.
5. Scan status is initialized to PENDING.
6. Future worker processing will analyze the project.

## 5. Scan Status

- PENDING
- PROCESSING
- COMPLETED
- FAILED
