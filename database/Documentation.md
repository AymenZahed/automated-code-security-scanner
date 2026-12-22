# Database and Storage Documentation

**Project:** Project 7 – Automated Code Security Scanner  
**Component:** Database and Storage  
**Services:** PostgreSQL 16, Redis 7

## 1. Overview

This component provides the supporting data services required by the Automated Code Security Scanner.

It consists of:

- **PostgreSQL:** Stores scan metadata and security findings.
- **Redis:** Handles temporary task queuing between the Security API and the Scanning Worker.

PostgreSQL uses the `scanner` schema, which contains two tables: `scans` and `findings`.

## 2. Database Structure

### 2.1. Relationship

The database implements a One-to-Many (1:N) relationship:

```text
scanner.scans 1 ─────────── many scanner.findings
```

- One scan can contain zero or multiple findings.
- Each finding belongs to exactly one scan.
- The relationship is implemented through `findings.scan_id`, referencing `scans.id`.

### 2.2. `scanner.scans`

Stores information about submitted source-code archives.

| Column | Type | Constraints | Description |
|---|---|---|---|
| `id` | UUID | Primary Key | Unique scan identifier. |
| `file_name` | TEXT | NOT NULL | Original name of the submitted archive. |
| `file_path` | TEXT | NOT NULL, UNIQUE | Reference or path used to locate the stored archive. |
| `status` | TEXT | NOT NULL, CHECK | Current scan status. |
| `created_at` | TIMESTAMPTZ | NOT NULL | Scan creation timestamp. |

**Allowed statuses:**

- `PENDING`: Waiting for processing.
- `PROCESSING`: Currently being scanned.
- `COMPLETED`: Successfully completed.
- `FAILED`: Processing failed.

**Expected status flow:**

```text
             ┌─────────────┐
             │   PENDING   │
             └──────┬──────┘
                    │
                    ▼
             ┌─────────────┐
             │ PROCESSING  │
             └──────┬──────┘
                    │
             ┌──────┴──────┐
             ▼             ▼
       ┌───────────┐  ┌───────────┐
       │ COMPLETED │  │  FAILED   │
       └───────────┘  └───────────┘
```

### 2.3. `scanner.findings`

Stores security issues detected by Bandit or Semgrep.

| Column | Type | Constraints | Description |
|---|---|---|---|
| `id` | UUID | Primary Key | Unique finding identifier. |
| `scan_id` | UUID | Foreign Key, NOT NULL | Associated scan identifier. |
| `rule_id` | TEXT | NOT NULL | Detection rule identifier. |
| `severity` | TEXT | NOT NULL, CHECK | Finding severity. |
| `message` | TEXT | NOT NULL | Security issue description. |
| `file_path` | TEXT | NOT NULL | Path of the affected source file. |
| `line_start` | INTEGER | NOT NULL | First affected line. |

**Allowed severity levels:** `low`, `medium`, `high`, `critical`.

### 2.4. Integrity Constraints

The database enforces the following rules:

- UUID primary keys identify scans and findings.
- `findings.scan_id` references `scans.id`.
- `ON DELETE CASCADE` removes associated findings when a scan is deleted.
- Each archive `file_path` must be unique.
- CHECK constraints validate scan statuses and finding severity.
- Indexes on `scans.status` and `findings.scan_id` support common queries.

## 3. Storage Architecture

Source-code archives are stored outside PostgreSQL.

- `file_name` stores the original uploaded archive name.
- `file_path` stores the reference or path used to locate the archive in storage.
- PostgreSQL stores structured scan metadata and security findings.
- Redis temporarily holds scanning tasks until workers process them.
- The Security API creates scan records and submits tasks.
- The Scanning Worker retrieves tasks, accesses the archive using `file_path`, performs scans, and stores results in PostgreSQL.

This separates persistent application data from temporary task management.

## 4. Docker and Environment Configuration

Both services are defined in `docker-compose.yml` and configured through the `.env` file.

### 4.1. Environment Variables

| Variable | Description | Service |
|---|---|---|
| `POSTGRES_DB` | Database name | PostgreSQL |
| `POSTGRES_USER` | Database username | PostgreSQL |
| `POSTGRES_PASSWORD` | Database password | PostgreSQL |
| `POSTGRES_PORT` | Host port | PostgreSQL |
| `REDIS_PASSWORD` | Redis authentication password | Redis |
| `REDIS_PORT` | Host port | Redis |

### 4.2. PostgreSQL Configuration

- Image: `postgres:16-alpine`
- Default host port: `5432`
- Database configuration is provided through environment variables.
- A persistent Docker volume, `postgres_data`, stores database files.

**Schema initialization:**

When `schema.sql` is mounted into `/docker-entrypoint-initdb.d/`, PostgreSQL executes it during the initialization of an empty data volume.

Initialization scripts are not automatically re-executed when an existing volume is reused. Schema changes can be applied manually:

```cmd
docker compose exec -T postgres psql -U scanner_user -d scanner < database/schema.sql
```

### 4.3. Redis Configuration

- Image: `redis:7-alpine`
- Default host port: `6379`
- Authentication is enabled through `REDIS_PASSWORD`.
- Append-only persistence is enabled using `--appendonly yes`.
- A persistent Docker volume, `redis_data`, stores Redis data.
- A health check verifies availability using authenticated `redis-cli ping`.

**Security:** The `.env` file contains sensitive credentials and must not be committed to Git.

## 5. Connectivity Tests

Both services provide health checks in Docker Compose.

**Check service status:**

```cmd
docker compose ps
```

**Test PostgreSQL:**

```cmd
docker compose exec postgres psql -U scanner_user -d scanner -c "SELECT current_database(), current_user;"
```

Expected result:

```text
scanner | scanner_user
```

**List database tables:**

```cmd
docker compose exec postgres psql -U scanner_user -d scanner -c "\dt scanner.*"
```

Expected tables:

```text
scanner.findings
scanner.scans
```

**Test Redis:**

```cmd
docker compose exec redis redis-cli -a YOUR_REDIS_PASSWORD ping
```

Expected result:

```text
PONG
```

Successful PostgreSQL query execution and a Redis `PONG` response confirm that both services accept connections.

## 6. API Integration – Student 1

The following describes the expected integration workflow between the Security API, Redis, and the Scanning Worker.

| Purpose | Field |
|---|---|
| Original archive name | `file_name` |
| Archive storage reference | `file_path` |
| Scan identifier | `scans.id` |
| Scan status | `status` |
| Finding identifier | `findings.id` |
| Finding's scan reference | `scan_id` |
| Finding severity | `severity` |
| Affected source file | `findings.file_path` |
| Finding line | `line_start` |

**Expected workflow:**

1. The Security API receives a source-code archive.
2. It creates a scan record with `file_name`, `file_path`, and `PENDING` status.
3. It obtains the generated scan UUID.
4. It submits a scanning task to Redis.
5. The Scanning Worker retrieves and processes the task.
6. The Worker accesses the archive using `file_path`.
7. The Worker inserts detected findings into PostgreSQL using the corresponding `scan_id`.
8. The scan status is updated to `COMPLETED` or `FAILED`.

**Integration requirement:** The Security API and Scanning Worker must use the same field names and agree on the meaning and format of `file_path` (the MinIO object reference, e.g. `scans/<scan_id>.zip`).

### 6.1. Python Database Interface (`app.database` & `app.services.db_service`)

**Session helpers (`app.database`):**

- `get_db()`: FastAPI dependency yielding a SQLAlchemy `Session`.
- `get_db_session()`: Context manager yielding a SQLAlchemy `Session` for the Worker.
- `check_db_connection() -> bool`: Runs `SELECT 1` to verify PostgreSQL connectivity.

**CRUD functions (`app.services.db_service`):**

- `create_scan(db, file_name, file_path, scan_id=None, status="PENDING") -> Scan`
  - Accepts an optional `scan_id` (`UUID | str`) generated before storing the archive in MinIO.
  - `file_path` stores the unique MinIO object key/reference (1–1024 characters).
- `get_scan_by_id(db, scan_id) -> Scan | None`
- `update_scan_status(db, scan_id, status) -> Scan | None`
  - Allowed statuses: `PENDING`, `PROCESSING`, `COMPLETED`, `FAILED`.
- `create_finding(db, scan_id, rule_id, severity, message, file_path, line_start) -> Finding`
- `create_findings_bulk(db, scan_id, findings_data) -> list[Finding]`
  - Inserts a list of finding dicts (`rule_id`, `severity`, `message`, `file_path`, `line_start`) in a single atomic transaction.
- `get_findings_by_scan_id(db, scan_id) -> list[Finding]`
- Errors raise `ValueError` for invalid inputs or `DatabaseOperationError` (after automatic transaction `rollback()`) on SQLAlchemy failures.

> **Important for Bandit integration:** `scanner.findings.severity` enforces lowercase values (`low`, `medium`, `high`, `critical`) and `line_start > 0`. `create_finding` and `create_findings_bulk` automatically normalize severity casing (e.g. `"HIGH"` -> `"high"`), and reject unsupported values with `ValueError`.

### 6.2. Redis Task Queue Contract (`app.services.redis_service`)

- **Stream key:** `QUEUE_NAME` (`SCAN_QUEUE_NAME` environment variable, default: `scan_jobs`).
- **Consumer group:** `GROUP_NAME` (`SCAN_CONSUMER_GROUP` environment variable, default: `scan_workers`).
- **Mechanism:** Redis Streams (`XADD` on submission, `XGROUP CREATE` + `XREADGROUP` + `XACK` on consumption).
- **Connection:** Configured via `REDIS_URL` (or `REDIS_HOST`, `REDIS_PORT`, `REDIS_PASSWORD`, `REDIS_DB`).

**Stream entry fields:**

```json
{
  "scan_id": "550e8400-e29b-41d4-a716-446655440000",
  "object_name": "550e8400-e29b-41d4-a716-446655440000.zip"
}
```

| Field | Type | Required | Description |
|---|---|---|---|
| `scan_id` | string (UUID) | Yes | Scan identifier in `scanner.scans`. |
| `object_name` | string | Yes | MinIO object reference stored in `scanner.scans.file_path`. |

**Queue functions (`app.services.redis_service`):**

- `get_redis_client(socket_timeout=15.0) -> redis.Redis` — Returns a configured Redis client (`decode_responses=True`).
- `enqueue_scan(scan_id, object_name) -> str` — Used by the API (`POST /scans/upload`) to submit a scan job via `XADD` and return the Redis Stream entry ID.
- `ensure_consumer_group(queue_name=..., group_name=...)` — Creates the consumer group with `MKSTREAM` (ignoring `BUSYGROUP`).
- `consume_scan_job(consumer_name="worker-1", block_ms=5000) -> tuple[str, dict[str, str]] | None` — Reads the next entry via `XREADGROUP` or returns `None` on timeout.
- `ack_scan_job(message_id) -> int` — Acknowledges a processed entry via `XACK`.
- `ping_redis() -> bool` — Connectivity check.
- Connection, timeout, authentication, or malformed entry errors raise `QueueOperationError` (subclass of `RuntimeError`).

### 6.3. Worker Recovery, Retries, and Dead-Letter Queue (DLQ)

The scanning worker (`worker/main.py`) processes Redis Stream entries from `QUEUE_NAME` (`scan_jobs`) inside consumer group `GROUP_NAME` (`scan_workers`) with at-least-once delivery guarantees:

- **Acknowledgment (`XACK`)**: A job is acknowledged **only** after `process_scan` completes, findings are persisted (replacing any previous findings for that `scan_id` to prevent duplicates), and the scan status is committed as `COMPLETED`.
- **Pending Job Recovery (`XAUTOCLAIM`)**: Before reading new jobs with `XREADGROUP`, the worker runs `XAUTOCLAIM` (`min_idle_time=PENDING_MIN_IDLE_TIME`, default `600000` ms / 10 minutes). If a previous worker Pod crashed or restarted before calling `XACK`, another worker claims and reprocesses the abandoned pending entry.
- **Retry Policy (`MAX_RETRIES = 3`)**: When `process_scan` raises an exception, `handle_failed_job` checks `attempts` (default `"0"`):
  - If `attempts < MAX_RETRIES`, a new entry is added to `scan_jobs` with `attempts` incremented by 1 and the old entry is acknowledged (`XACK`) inside a Redis transaction (`pipeline(transaction=True)`). The scan remains in `PROCESSING` until retried.
- **Dead-Letter Queue (`DLQ_NAME = "scan_jobs_dlq"`)**:
  - **Purpose**: Prevents permanently failing jobs (corrupted archives, missing MinIO objects, repeated scanner crashes) from looping infinitely or blocking the consumer group's `XPENDING` list.
  - Once `attempts >= MAX_RETRIES`, `handle_failed_job` atomically writes the job metadata (`scan_id`, `object_name`, `attempts`, truncated `error`, `failed_at`) to the `scan_jobs_dlq` stream and acknowledges (`XACK`) the original entry in `scan_jobs`.
  - Immediately after moving the job to `scan_jobs_dlq`, `mark_scan_failed` updates the scan record in PostgreSQL to `FAILED`.
- **Connection Recovery**: On `redis.RedisError`, the worker closes the stale Redis client, waits 5 seconds, and creates a fresh client via `get_redis_client()` so it recovers cleanly when the Redis Pod restarts.

### 6.4. Kubernetes Database Initialization and Persistence

Kubernetes manifests under `kubernetes/` configure persistent storage and reproducible schema initialization:

- **Persistent Storage (`ReadWriteOnce` PVCs)**:
  - `kubernetes/database/postgres-pvc.yaml` (`postgres-pvc`, `1Gi`) mounts at `/var/lib/postgresql/data` in `postgres`.
  - `kubernetes/database/redis-pvc.yaml` (`redis-pvc`, `1Gi`) mounts at `/data` in `redis` with `--appendonly yes` (AOF persistence).
  - Both Deployments use `strategy: type: Recreate` so a restarting Pod releases its `ReadWriteOnce` PVC before the replacement Pod mounts it.
- **Reproducible Schema Initialization (`postgres-init`)**:
  - `kubernetes/database/schema-configmap.yaml` (`postgres-schema` ConfigMap) stores the idempotent DDL (`CREATE SCHEMA IF NOT EXISTS`, `CREATE TABLE IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`).
  - `kubernetes/database/postgres-init.yaml` runs a Kubernetes `Job` that waits for `pg_isready` and applies `/schema/schema.sql` with `psql -v ON_ERROR_STOP=1`.
- **Environment Configuration**:
  - Kubernetes Pods receive `POSTGRES_*` and `REDIS_*` from `scanner-configmap` (`kubernetes/config/configmap.yaml`) and `scanner-secrets` (`kubernetes/config/secrets.yaml`), without requiring `DATABASE_URL` or `REDIS_URL`. Both `app/database.py` and `app/services/redis_service.py` build connection URLs dynamically from those variables.


## 7. Project Files

```text
database/
├── .gitignore
├── schema.sql
├── Documentation.md
└── docs/
    ├── database-schema.png
    └── ER-diagram.pdf
```

| File | Purpose |
|---|---|
| `.env` (local, not committed) | Stores local service configuration and credentials. |
| `.gitignore` | Prevents sensitive and unnecessary files from being committed. |
| `schema.sql` | Defines the PostgreSQL schema and database objects. |
| `Documentation.md` | Documents database structure, service configuration, tests, and integration requirements. |
| `docs/database-schema.png` | Provides a visual representation of the database schema. |
| `docs/ER-diagram.pdf` | Provides the Entity-Relationship diagram. |
