# Automated Code Security Scanner

## Overview

Automated Code Security Scanner is a platform that analyzes source-code archives to identify potential security issues.

Users upload ZIP archives containing Python source code. The application processes scanning tasks asynchronously using Bandit and persists the detected findings.

## Main Features

- ZIP archive upload with validation (file type, empty file, invalid archive, 20 MB limit).
- Asynchronous scan processing through Redis Streams.
- Bandit security analysis in a background worker.
- PostgreSQL persistence for scans and findings.
- MinIO object storage for uploaded archives.
- Docker Compose environments for development and isolated testing.
- Jenkins Multibranch CI/CD with automated tests, Bandit, SHA-tagged images, and GHCR publishing from `main`.
- Kubernetes manifests for the deployment track (Student 5 scope).

## Technology Stack

| Component | Technology |
|---|---|
| Backend API | Python, FastAPI |
| Security Scanner | Bandit |
| Database | PostgreSQL |
| Task Queue | Redis Streams |
| Object Storage | MinIO |
| Containerization | Docker, Docker Compose |
| CI/CD | Jenkins Multibranch Pipeline |
| Orchestration | Kubernetes |
| Testing | Pytest |

## Architecture

The application consists of two main services:

- **API Service:** validates uploads, stores archives in MinIO, creates scan records in PostgreSQL, and enqueues jobs in Redis.
- **Scanning Worker:** consumes Redis jobs, downloads archives from MinIO, runs Bandit, stores findings in PostgreSQL, and updates scan status.

PostgreSQL stores scan metadata and findings. Redis provides the asynchronous job stream. MinIO stores the uploaded ZIP archives.

Detailed design: [`docs/backend/architecture.md`](docs/backend/architecture.md).

## Quick Start

### 1. Configure the environment

```bash
cp .env.example .env
```

Set strong local values for `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, and `MINIO_ROOT_PASSWORD`, and keep the credentials in `DATABASE_URL` and `REDIS_URL` consistent. Never commit `.env`.

### 2. Start the stack

```bash
docker compose up --build -d
docker compose ps
curl http://localhost:8000/health
```

### 3. Use the API

- Swagger UI: `http://localhost:8000/docs`
- Upload a ZIP archive:

```bash
curl -F "file=@project.zip" http://localhost:8000/scans/upload
```

- Retrieve scan status and findings:

```bash
curl http://localhost:8000/scans/<scan_id>
curl http://localhost:8000/scans/<scan_id>/findings
```

Stop the stack with `docker compose down`. Use `docker compose down -v` to also remove the development volumes and re-run database initialization.

## API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | API health check |
| `POST` | `/scans/upload` | Upload a ZIP archive; returns `202 Accepted` |
| `GET` | `/scans/{scan_id}` | Retrieve scan metadata and status |
| `GET` | `/scans/{scan_id}/findings` | Retrieve findings for a scan |

Unknown scans return `404`; invalid UUIDs return `422`.

## Configuration

Configuration is supplied through environment variables, normally via `.env` created from `.env.example`.

| Variable | Purpose |
|---|---|
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | PostgreSQL credentials and database |
| `DATABASE_URL` | Full PostgreSQL connection URL |
| `REDIS_PASSWORD`, `REDIS_URL` | Redis authentication and connection URL |
| `MINIO_ENDPOINT` | MinIO API endpoint |
| `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD` | MinIO credentials |
| `MINIO_BUCKET` | Bucket used for uploaded archives |
| `MINIO_SECURE` | Enable TLS for MinIO when `true` |
| `MAX_UPLOAD_SIZE_MB` | Maximum upload size, default `20` |

## Testing and Security Checks

The test suite contains 56 tests covering the API, database, MinIO service, Redis queue, worker retries, DLQ behavior, ZIP extraction safety, and real Bandit integration.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
.venv/bin/pytest tests/ -v
.venv/bin/bandit -r app worker -ll -ii
```

The integration tests require the isolated test services and their environment variables. The complete commands, test credentials, and cleanup steps are in [`docs/ci-cd.md`](docs/ci-cd.md#6-local-test-environment).

## CI/CD

Jenkins is the CI/CD platform for this project; no GitHub Actions workflow is used. The repository root contains the Declarative [`Jenkinsfile`](Jenkinsfile), intended to run as a Multibranch Pipeline connected to GitHub through a webhook.

| Branch | Tests | Bandit | Build SHA-tagged images | Push to GHCR | Deploy |
|---|---|---|---|---|---|
| `dev` | yes | no | yes | no | no |
| `main` | yes | yes | yes | yes | reserved / disabled |
| `feat/Automated-Testing` (temporary) | yes | no | yes | no | no |

The pipeline serializes builds with the `scanner-test-stack` lock, uses isolated test ports and volumes, publishes JUnit results, archives reports, and cleans up the isolated stack. Images are tagged with the full Git commit SHA, and no `latest` tag is pushed.

Setup, branch behavior, verified builds, GHCR publishing, and troubleshooting: [`docs/ci-cd.md`](docs/ci-cd.md).

## Documentation

- [Architecture](docs/backend/architecture.md)
- [Docker environment and images](docs/docker-setup.md)
- [Jenkins CI/CD](docs/ci-cd.md)
- [Git workflow](docs/git-workflow.md)
- [Sprint 2 verification report](report.md)

## Project Structure

```text
api/
app/
worker/
database/
kubernetes/
tests/
docs/
.github/
docker-compose.yml
docker-compose.test.yml
Jenkinsfile
requirements.txt
```

## Team Members

| Student | Role | GitHub |
|---|---|---|
| Student 1 | Application Developer | TBD |
| Student 2 | Database Engineer | TBD |
| Student 3 | Containerization Engineer | TBD |
| Student 4 | CI/CD Engineer | TBD |
| Student 5 | Kubernetes Engineer | TBD |

## Project Status

Sprint 2 integration and CI/CD verification is documented in [`report.md`](report.md). Local Docker, persistence, tests, Bandit, and the Jenkins common pipeline are verified. The main-only Bandit and GHCR stages still require a fresh `main` branch build.
