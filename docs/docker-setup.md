# Docker Environment & Image Guide

This document covers the containerized setup for the **Automated Code Security Scanner** (`api`, `worker`, `postgres`, `redis`, and `minio`).

## 1. Environment Setup

Create your local `.env` file from the template (never commit `.env`):

```bash
cp .env.example .env
```

Set strong local values for `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `MINIO_ROOT_PASSWORD`, and matching credentials inside `DATABASE_URL` and `REDIS_URL`.

## 2. Services & Networking

All containers run on the `scanner-network` bridge network and communicate using Docker service names:

| Service | Container | Purpose | Internal Host / Port |
|---|---|---|---|
| `api` | `scanner-api` | FastAPI backend | `api:8000` |
| `worker` | `scanner-worker` | Background scan worker | — |
| `postgres` | `scanner-postgres` | Scan & findings database | `postgres:5432` |
| `redis` | `scanner-redis` | Task queue (password protected) | `redis:6379` |
| `minio` | `scanner-minio` | S3-compatible object storage | `minio:9000` (Console `9001`) |
| `minio-init` | `scanner-minio-init` | Creates `MINIO_BUCKET` on startup | — |

## 3. Persistent Volumes

- `postgres_data` -> `/var/lib/postgresql/data`
- `redis_data` -> `/data`
- `minio_data` -> `/data`
- `uploads_data` -> `/app/uploads` (shared between `api` and `worker`)
- `reports_data` -> `/app/reports` (shared between `api` and `worker`)

## 4. Local Build & Run Commands

Start the complete stack (building `api` and `worker` images):

```bash
docker compose up --build -d
```

Check container status and logs:

```bash
docker compose ps
docker compose logs -f
```

Build standalone images directly from the repository root:

```bash
docker build -f api/Dockerfile -t security-scanner-api:latest .
docker build -f worker/Dockerfile -t security-scanner-worker:latest .
```

Stop containers (preserving volumes):

```bash
docker compose down
```

Reset containers and volumes (e.g., to re-run `database/schema.sql` initialization):

```bash
docker compose down -v
```

## 5. Image Naming & Tagging Convention (CI/CD)

The Compose file parameterizes image names and tags via environment variables so local builds and Jenkins CI/CD stay consistent:

- **Local defaults:**
  - `security-scanner-api:latest`
  - `security-scanner-worker:latest`
- **CI / GitHub Container Registry (GHCR) tagging:**
  - Set `API_IMAGE=ghcr.io/<owner>/security-scanner-api`
  - Set `WORKER_IMAGE=ghcr.io/<owner>/security-scanner-worker`
  - Set `IMAGE_TAG=<full-git-commit-sha>`

The Jenkins pipeline tags local images with the full Git SHA on `dev` and `feat/Automated-Testing`, and pushes the same immutable SHA tags to GHCR only from `main`. It does not push `latest`.

Example CI build commands:

```bash
docker build -f api/Dockerfile -t "ghcr.io/$GHCR_OWNER/security-scanner-api:$GIT_COMMIT" .
docker build -f worker/Dockerfile -t "ghcr.io/$GHCR_OWNER/security-scanner-worker:$GIT_COMMIT" .
```

## 6. Validation Commands

- **API health check:** `curl http://localhost:8000/health`
- **PostgreSQL schema check:** `docker compose exec postgres psql -U scanner_user -d scanner -c "\dt scanner.*"`
- **Redis connectivity check:** `docker compose exec redis sh -c 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli ping'`
- **MinIO bucket check:** `docker compose exec minio sh -c 'mc alias set local http://localhost:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null && mc ls local/$MINIO_BUCKET'`
