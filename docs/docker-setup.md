# Docker Environment & Image Guide

This document covers the containerized setup for the **Automated Code Security Scanner** (`api`, `worker`, `postgres`, `redis`, and `minio`): how to build the images, tag them, run the complete stack with Docker Compose, and how the published images are consumed by CI/CD and Kubernetes.

## 1. Environment Setup

Create your local `.env` file from the template (never commit `.env`):

```bash
cp .env.example .env
```

Set strong local values for `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `MINIO_ROOT_PASSWORD`, and matching credentials inside `DATABASE_URL` and `REDIS_URL`.

Rules enforced by the project:

- `.env` is listed in `.gitignore` (verified with `git check-ignore .env`) and is also excluded from the build context by `.dockerignore`, so local secrets never reach Git or an image layer.
- No Dockerfile and no Compose file contains a real credential. Every secret is read from the environment, and Compose fails fast with `variable is required` when one is missing.
- `.env.example` contains placeholders only.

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

Startup order is declared with `depends_on` + conditions, so a service only starts when its dependencies are usable:

1. `postgres`, `redis`, `minio` must report **healthy** (each has a `healthcheck`).
2. `minio-init` runs afterwards and must **exit successfully** (`condition: service_completed_successfully`) — this guarantees `MINIO_BUCKET` exists before `api` and `worker` start.
3. `api` and `worker` start last and wait for all of the above.

Host port exposure:

- `postgres`, `redis` and `minio` are bound to `127.0.0.1` only, so the data plane is never reachable from the network.
- `api` publishes `${API_PORT:-8000}` because it is the application entry point.

## 3. Persistent Volumes

- `postgres_data` -> `/var/lib/postgresql/data`
- `redis_data` -> `/data`
- `minio_data` -> `/data`
- `uploads_data` -> `/app/uploads` (shared between `api` and `worker`)
- `reports_data` -> `/app/reports` (shared between `api` and `worker`)

`docker compose down` keeps these volumes; `docker compose down -v` deletes them.

## 4. Image Build & Tagging

### 4.1 Build context

Both images are built from the repository root (`context: .`) with their own Dockerfile:

| Image | Dockerfile | Contents |
|---|---|---|
| `security-scanner-api` | `api/Dockerfile` | `requirements.txt` + `app/` |
| `security-scanner-worker` | `worker/Dockerfile` | `requirements.txt` + `app/` + `worker/` |

`.dockerignore` keeps `.git`, `docs`, `tests`, `.env*`, caches and local `uploads/`/`reports/` out of the context, so builds stay small and reproducible.

### 4.2 Dockerfile hardening (applies to both images)

- **Base image pinned:** `python:3.11.18-slim-bookworm` — an exact Python patch release on a fixed Debian release, not a floating `slim`/`latest` tag.
- **Non-root:** both images create `appuser`/`appgroup` and switch with `USER appuser` before `CMD`. The only root operation is `pip install` during the build.
- **Layer hygiene:** dependencies are installed before the source copy (cache friendly), `COPY --chown` avoids a redundant `chown -R` layer, and `--no-compile` plus `PYTHONDONTWRITEBYTECODE=1` prevents useless `.pyc` layers.
- **No extra packages:** the images contain no compilers, package managers or OS tooling beyond the slim base; `pip` cache is disabled (`PIP_NO_CACHE_DIR=1`).
- **OCI labels:** `org.opencontainers.image.revision` and `org.opencontainers.image.created` are filled from `GIT_COMMIT`/`BUILD_DATE` build args, so a published image is traceable back to a commit.
- **Health checks:** `HEALTHCHECK` is defined in the image itself (HTTP check for the API, process check for the worker), so the same probe works in Compose and outside it.
- **Startup command:** `uvicorn app.main:app --host 0.0.0.0 --port 8000` (API) and `python worker/main.py` (worker).

### 4.3 Build commands

Build both images with the immutable Git commit SHA as tag (recommended — this is exactly what CI does):

```bash
SHA=$(git rev-parse HEAD)
docker build -f api/Dockerfile     --build-arg GIT_COMMIT="$SHA" -t "security-scanner-api:$SHA" .
docker build -f worker/Dockerfile  --build-arg GIT_COMMIT="$SHA" -t "security-scanner-worker:$SHA" .
```

Or let Compose build them with the tag taken from `IMAGE_TAG`:

```bash
export IMAGE_TAG=$(git rev-parse HEAD)
docker compose build
```

`latest` remains the local default for quick experiments only; releases and deployments must never rely on it.

## 5. Docker Compose Workflow

### 5.1 Start the complete stack

```bash
cp .env.example .env            # once, then edit the passwords
docker compose up --build -d --wait
```

`--wait` blocks until every health check passes (including the one-shot `minio-init`).

### 5.2 Inspect

```bash
docker compose ps
docker compose logs -f api worker
```

### 5.3 Verify the API

```bash
curl http://localhost:8000/health
# {"status":"OK","message":"Security Scanner is running"}
```

### 5.4 Upload a ZIP and follow the scan

```bash
curl -F "file=@project.zip;type=application/zip" http://localhost:8000/scans/upload
# {"scan_id":"...","status":"PENDING",...}

curl http://localhost:8000/scans/<scan_id>            # -> status COMPLETED (handled by the worker)
curl http://localhost:8000/scans/<scan_id>/findings   # Bandit findings
curl http://localhost:8000/scans/<scan_id>/report/json
curl http://localhost:8000/scans/<scan_id>/report/pdf
```

### 5.5 Restart behaviour

```bash
docker compose restart api worker
```

Containers use `restart: unless-stopped`, so they come back after a Docker daemon reboot as well. Uploads and reports live in named volumes and scans live in PostgreSQL, so all data survives a restart — re-run step 5.3/5.4 to confirm.

### 5.6 Stop / reset

```bash
docker compose down        # stop, keep volumes
docker compose down -v     # stop and delete volumes (re-runs schema.sql + bucket init)
```

## 6. Image Tagging & GHCR / Kubernetes

### 6.1 Tag contract

| Tag | Mutability | Producer | Consumer |
|---|---|---|---|
| `security-scanner-{api,worker}:<full-git-sha>` | immutable | local build, Jenkins (`IMAGE_TAG = git rev-parse HEAD`) | releases, troubleshooting |
| `ghcr.io/<owner>/security-scanner-{api,worker}:<full-git-sha>` | immutable | Jenkins `Push Images to GHCR` (`main`) | production / pinned deployments |
| `ghcr.io/<owner>/security-scanner-{api,worker}:main` | movable | Jenkins `Push Images to GHCR` (`main`) | Kubernetes manifests (default) |

The API and the Worker are always built and pushed with the **same** `IMAGE_TAG`, so a deployment can never mix an API image from one commit with a Worker image from another.

There is deliberately **no `latest` push** in CI.

### 6.2 Local Compose vs. GHCR names

Compose parameterises the image reference, so the same file runs local builds or published images:

```bash
# local build (default)
docker compose up -d

# run the images published by Jenkins instead of building
API_IMAGE=ghcr.io/aymenzahed/security-scanner-api \
WORKER_IMAGE=ghcr.io/aymenzahed/security-scanner-worker \
IMAGE_TAG=<full-git-sha> \
docker compose pull && docker compose up -d --no-build
```

### 6.3 Kubernetes

`kubernetes/application/api.yaml` and `kubernetes/application/worker.yaml` reference the published GHCR images:

```yaml
image: ghcr.io/aymenzahed/security-scanner-api:main
imagePullPolicy: Always
```

`main` is a **movable** tag, so `imagePullPolicy` must be `Always`. With `IfNotPresent` a node could keep
running a cached, outdated image instead of the freshly published build.

To deploy an exact, immutable build, pin the commit SHA — an immutable tag never changes, so `IfNotPresent`
becomes correct (and faster) once pinned:

```bash
SHA=$(git rev-parse HEAD)
kubectl -n scanner set image deploy/scanner-api  api=ghcr.io/aymenzahed/security-scanner-api:$SHA
kubectl -n scanner set image deploy/scanner-worker worker=ghcr.io/aymenzahed/security-scanner-worker:$SHA
```

> **Visibility:** GHCR packages are private by default. If the packages are not public, create a pull secret in the `scanner` namespace and reference it with `imagePullSecrets` in both deployments:
> `kubectl -n scanner create secret docker-registry ghcr-pull --docker-server=ghcr.io --docker-username=<github-user> --docker-password=<pat>`

## 7. Configuration, Security & Limits

| Concern | Implementation |
|---|---|
| Secrets | Read from `.env` at run time; Compose uses `${VAR:?message}` so a missing secret aborts the start |
| `.env` in Git | ignored (`.gitignore`) and excluded from the build context (`.dockerignore`) |
| Credentials in images | none — build args are only `GIT_COMMIT` and `BUILD_DATE` |
| Restart policy | `restart: unless-stopped` on every long-running service; `restart: "no"` for the one-shot `minio-init` |
| Resource limits | `mem_limit`/`cpus` per service: api `768m`/`1.0`, worker `768m`/`1.0`, postgres `512m`/`1.0`, redis `256m`/`0.5`, minio `512m`/`1.0` |
| Privilege escalation | `security_opt: no-new-privileges:true` on `api` and `worker`, which also run as non-root |
| Pinned supporting images | `postgres:16.16-alpine`, `redis:7.4.12-alpine`, `pgsty/minio:RELEASE.2026-08-04T00-00-00Z` — **identical pins in both `docker-compose.yml` and `docker-compose.test.yml`**, no floating `postgres:16-alpine` / `redis:7-alpine` tags anywhere |

Bump the supporting pins deliberately (one at a time, then re-run section 8) instead of moving to `latest`.

## 8. Validation Commands

Run these before declaring a release candidate:

```bash
# 1. Compose configuration is valid (both files)
docker compose config --quiet
docker compose -f docker-compose.test.yml config --quiet

# 2. Both custom images build
docker build -f api/Dockerfile    -t security-scanner-api:local .
docker build -f worker/Dockerfile -t security-scanner-worker:local .

# 3. Full stack up and healthy
docker compose up --build -d --wait
docker compose ps

# 4. API health
curl http://localhost:8000/health

# 5. End-to-end scan (see section 5.4) -> status must reach COMPLETED

# 6. Restart and confirm data survives
docker compose restart api worker
curl http://localhost:8000/health
curl http://localhost:8000/scans/<scan_id>

# 7. Cleanup
docker compose down -v
```

Additional checks:

- **PostgreSQL schema:** `docker compose exec postgres psql -U scanner_user -d scanner -c "\dt scanner.*"`
- **Redis connectivity:** `docker compose exec redis sh -c 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli ping'`
- **MinIO bucket:** `docker compose exec minio sh -c 'mc alias set local http://localhost:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null && mc ls local/$MINIO_BUCKET'`
- **Non-root check:** `docker compose exec api id -u` must not print `0`
- **Image traceability:** `docker image inspect security-scanner-api:<sha> --format '{{index .Config.Labels "org.opencontainers.image.revision"}}'`
