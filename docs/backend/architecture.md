# Automated Code Security Scanner

## 1. Project Overview

The Automated Code Security Scanner is a system designed to receive source-code ZIP archives, analyze them asynchronously, and store security findings.

The application is composed of:

- **FastAPI:** REST API and scan coordination.
- **PostgreSQL:** persistent storage for scans and findings.
- **MinIO:** object storage for uploaded ZIP archives.
- **Redis:** asynchronous job queue using Redis Streams.
- **Worker:** background processing and Bandit security analysis.

Docker Compose manages the application services.

## 2. High-Level Architecture

```text
                    +----------------------+
                    |   Client / Frontend  |
                    +----------+-----------+
                               |
                         HTTP REST API
                               |
                    +----------v-----------+
                    |    FastAPI Backend   |
                    | - Upload validation  |
                    | - Scan management    |
                    +---+---------+----+---+
                        |         |    |
                        v         v    v
                   PostgreSQL   MinIO  Redis
                   Scan data    ZIP    Stream
                   Findings     files  scan_jobs
                                  |       |
                                  |       v
                                  |   +---+-----------+
                                  +-->|    Worker     |
                                      | - Download ZIP|
                                      | - Run Bandit  |
                                      | - Save results|
                                      +-------+-------+
                                              |
                                              v
                                         PostgreSQL
```

## 3. Main Components and Responsibilities

### 3.1 FastAPI Backend

The FastAPI backend exposes the REST API and coordinates scan creation.

Responsibilities:

- Receive HTTP requests.
- Validate uploaded ZIP archives.
- Enforce the maximum upload size of 20 MB.
- Store uploaded archives in MinIO.
- Create scan records in PostgreSQL.
- Enqueue scan jobs in Redis.
- Return appropriate HTTP responses and errors.

The backend delegates security analysis to the Worker.

### 3.2 PostgreSQL

PostgreSQL stores persistent application data.

Main tables:

- `scanner.scans`: scan metadata, file information, status, and creation date.
- `scanner.findings`: security findings associated with scans.

A scan can have zero or multiple findings.

Possible scan statuses:

- `PENDING`
- `PROCESSING`
- `COMPLETED`
- `FAILED`

### 3.3 MinIO

MinIO provides object storage for uploaded ZIP archives.

Responsibilities:

- Store uploaded source-code archives.
- Keep file contents separate from database records.
- Allow the Worker to download archives for analysis.

The database stores the object name or storage key instead of the ZIP contents.

### 3.4 Redis

Redis is used as an asynchronous job queue.

The backend publishes scan jobs to the Redis Stream named `scan_jobs`.

Each job contains:

- `scan_id`
- `object_name`

The Worker consumes jobs from this stream using a Redis consumer group.

PostgreSQL remains the persistent storage for scan information and results.

### 3.5 Background Worker

The Worker is implemented in `worker/main.py`.

Responsibilities:

- Consume scan jobs from Redis.
- Retrieve ZIP archives from MinIO.
- Extract source files.
- Run Bandit for Python security analysis.
- Collect security findings.
- Save findings in PostgreSQL.
- Update scan status.

The Worker processes scans independently of HTTP requests.

## 4. Main Scan Workflow

1. The client sends a ZIP archive to `POST /scans/upload`.
2. FastAPI validates the extension, file content, and size.
3. FastAPI uploads the archive to MinIO.
4. FastAPI creates a scan record in PostgreSQL with status `PENDING`.
5. FastAPI publishes a job to the Redis Stream `scan_jobs`.
6. The Worker consumes the job.
7. The Worker updates the scan status to `PROCESSING`.
8. The Worker downloads the ZIP archive from MinIO.
9. The Worker runs Bandit to analyze Python source files.
10. The Worker saves detected findings in PostgreSQL.
11. The Worker updates the scan status to `COMPLETED` or `FAILED`.

## 5. REST API

### 5.1 Health Check

**Endpoint:** `GET /health`

Checks whether the API is available.

Example response:

```json
{
  "status": "OK",
  "message": "Security Scanner API is running"
}
```

### 5.2 Upload a Scan

**Endpoint:** `POST /scans/upload`

Accepts a ZIP archive using `multipart/form-data`.

Validation rules:

- Only ZIP files are accepted.
- Empty files are rejected.
- Invalid ZIP archives are rejected.
- Maximum file size: 20 MB.

Successful upload returns HTTP `202 Accepted`.

Example response:

```json
{
  "scan_id": "generated-uuid",
  "filename": "project.zip",
  "status": "PENDING",
  "message": "Project uploaded successfully"
}
```

### 5.3 Scan Retrieval Endpoints

Both endpoints are implemented and covered by the automated tests.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/scans/{scan_id}` | Retrieve scan information and status; returns `404` for an unknown UUID and `422` for an invalid UUID |
| GET | `/scans/{scan_id}/findings` | Retrieve all findings for a scan; returns `404` for an unknown scan |

## 6. Scan Status Lifecycle

| Status | Meaning |
|---|---|
| `PENDING` | Scan created and waiting for processing |
| `PROCESSING` | Worker is analyzing the source code |
| `COMPLETED` | Analysis completed successfully |
| `FAILED` | Analysis could not be completed |

Typical lifecycle:

```text
PENDING ---> PROCESSING ---> COMPLETED
                  |
                  +--------> FAILED
```

## 7. Project Directory Structure

```text
automated-code-security-scanner/
|
├── api/
|   └── Dockerfile
├── app/
|   ├── main.py
|   ├── database.py
|   ├── models/
|   ├── routes/
|   └── services/
|
├── worker/
|   ├── Dockerfile
|   └── main.py
|
├── database/
|   └── schema.sql
|
├── kubernetes/
|
├── tests/
|   ├── conftest.py
|   ├── test_api.py
|   ├── test_database.py
|   ├── test_minio_service.py
|   ├── test_redis_queue.py
|   └── test_worker.py
|
├── docs/
|   ├── backend/
|   |   └── architecture.md
|   ├── ci-cd.md
|   ├── docker-setup.md
|   └── git-workflow.md
|
├── docker-compose.yml
├── docker-compose.test.yml
├── requirements.txt
├── .env.example
├── .gitignore
├── Jenkinsfile
└── README.md
```

## 8. Configuration and Environment

Application services are configured using environment variables.

Main configuration includes:

- `DATABASE_URL`: PostgreSQL connection.
- `REDIS_URL`: Redis connection.
- `MINIO_ENDPOINT`: MinIO endpoint.
- `MINIO_ROOT_USER`: MinIO access username.
- `MINIO_ROOT_PASSWORD`: MinIO access password.
- `MINIO_BUCKET`: MinIO bucket name.

The real `.env` file contains local configuration and secrets. It must never be committed to the repository.

## 9. Development Responsibilities

- **Backend:** REST API, upload validation, scan creation, and service coordination.
- **Worker:** asynchronous security analysis and result persistence.
- **Infrastructure:** Docker Compose and service configuration.
- **Database:** scan and finding data models.
- **Frontend/client:** upload interaction and scan result presentation.

## 10. Conclusion

The architecture separates API request handling, file storage, task queuing, background security analysis, and persistent data storage.

This design allows the backend and Worker to operate independently and provides a foundation for future improvements.
