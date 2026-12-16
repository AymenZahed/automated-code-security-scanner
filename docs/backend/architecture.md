# Automated Code Security Scanner

## 1. Project Overview

The Automated Code Security Scanner is a system designed to receive source-code ZIP archives, analyze them asynchronously, and store security findings.

The application is composed of:

- **FastAPI:** REST API and scan coordination.
- **PostgreSQL:** Persistent storage for scans and findings.
- **MinIO:** Object storage for uploaded ZIP archives.
- **Redis:** Asynchronous job queue using Redis Streams.
- **Worker:** Background processing and Bandit security analysis.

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
                   | - Report downloads   |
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

                   FastAPI generates JSON and PDF
                   reports from PostgreSQL records.
```

## 3. Main Components and Responsibilities

### 3.1 FastAPI Backend

The FastAPI backend exposes the REST API and coordinates scan creation and report downloads.

Responsibilities:

- Receive HTTP requests.
- Validate uploaded ZIP archives.
- Enforce the maximum upload size of 20 MB.
- Store uploaded archives in MinIO.
- Create scan records in PostgreSQL.
- Enqueue scan jobs in Redis.
- Retrieve scan information and findings.
- Generate and provide downloadable JSON and PDF reports.
- Return appropriate HTTP responses and errors.

The backend delegates security analysis to the Worker.

### 3.2 PostgreSQL

PostgreSQL stores persistent application data.

Main tables:

- `scanner.scans`: Scan metadata, file information, status, and creation date.
- `scanner.findings`: Security findings associated with scans.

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
12. The client can retrieve scan information, findings, and downloadable reports through the REST API.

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

### 5.3 Retrieve Scan Information

**Endpoint:** `GET /scans/{scan_id}`

Retrieves information about a specific scan, including its ID, filename, status, and creation timestamp.

Example request:

```bash
curl http://localhost:8000/scans/{scan_id}
```

Possible responses:

- `200 OK`: Scan information retrieved successfully.
- `404 Not Found`: Scan does not exist or the identifier is not found.
- `422 Unprocessable Entity`: Invalid UUID format.

### 5.4 Retrieve Scan Findings

**Endpoint:** `GET /scans/{scan_id}/findings`

Retrieves the security findings associated with a specific scan.

Finding information includes:

- Rule ID.
- Severity.
- Message.
- File path.
- Line number.

Example request:

```bash
curl http://localhost:8000/scans/{scan_id}/findings
```

Possible responses:

- `200 OK`: Findings retrieved successfully. An empty list is returned if no findings exist.
- `404 Not Found`: Scan does not exist.
- `422 Unprocessable Entity`: Invalid UUID format.

### 5.5 Download Security Scan Reports

The application provides two downloadable report formats: JSON and PDF.

Reports are generated using existing scan and finding records stored in PostgreSQL. They do not create duplicate scan or finding records.

Reports are available only when the scan status is `COMPLETED`.

#### 5.5.1 Download JSON Report

**Endpoint:** `GET /scans/{scan_id}/report/json`

Generates and downloads a JSON report containing:

- Scan ID.
- Filename.
- Scan status.
- Creation timestamp.
- Total number of findings.
- Finding details:
  - Rule ID.
  - Severity.
  - Message.
  - File path.
  - Line number.

Example request:

```bash
curl -X GET \
  http://localhost:8000/scans/{scan_id}/report/json \
  -o scan-report.json
```

Example JSON response:

```json
{
  "scan_id": "generated-uuid",
  "filename": "project.zip",
  "status": "COMPLETED",
  "created_at": "2026-12-16T10:30:00+00:00",
  "total_findings": 1,
  "findings": [
    {
      "rule_id": "B101",
      "severity": "HIGH",
      "message": "Example security finding",
      "file_path": "src/example.py",
      "line_number": 15
    }
  ]
}
```

If no findings are detected, the report contains:

```json
{
  "total_findings": 0,
  "findings": []
}
```

The response uses the `application/json` content type and is provided as a downloadable attachment.

#### 5.5.2 Download PDF Report

**Endpoint:** `GET /scans/{scan_id}/report/pdf`

Generates and downloads a readable PDF report containing:

- Scan information.
- Filename and scan status.
- Creation timestamp.
- Total number of findings.
- Severity summary for critical, high, medium, and low findings.
- Detailed information about each finding.

If no findings are detected, the PDF displays:

`No security findings were detected.`

Example request:

```bash
curl -X GET \
  http://localhost:8000/scans/{scan_id}/report/pdf \
  -o scan-report.pdf
```

The response uses the `application/pdf` content type and is provided as a downloadable attachment.

#### 5.5.3 Report Endpoint Responses and Errors

| HTTP Status | Description |
|---|---|
| `200 OK` | Report generated and downloaded successfully. |
| `404 Not Found` | The requested scan does not exist. |
| `409 Conflict` | Report is not available because the scan is not completed. |
| `422 Unprocessable Entity` | Invalid scan UUID format. |

The report endpoints use the following content types:

- JSON report: `application/json`
- PDF report: `application/pdf`

Both endpoints retrieve findings belonging to the requested scan.

## 6. Scan Status Lifecycle

| Status | Meaning |
|---|---|
| `PENDING` | Scan created and waiting for processing. |
| `PROCESSING` | Worker is analyzing the source code. |
| `COMPLETED` | Analysis completed successfully. |
| `FAILED` | Analysis could not be completed. |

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
├── app/
|   ├── __init__.py
|   ├── main.py
|   ├── database.py
|   |
|   ├── routes/
|   |   ├── __init__.py
|   |   └── scans.py
|   |
|   ├── models/
|   |   ├── __init__.py
|   |   ├── scan.py
|   |   └── finding.py
|   |
|   └── services/
|       ├── __init__.py
|       ├── minio_service.py
|       ├── redis_service.py
|       └── report_service.py
|
├── worker/
|   ├── Dockerfile
|   └── main.py
|
├── tests/
|   ├── __init__.py
|   ├── test_api.py
|   └── test_reports.py
|
├── docs/
|   ├── backend/
|   |   └── architecture.md
|   ├── git-workflow.md
|   └── Kubernetes/
|       └── kubernetes-setup.md
|
├── docker-compose.yml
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

- **Backend:** REST API, upload validation, scan creation, scan retrieval, and report generation.
- **Worker:** Asynchronous security analysis and result persistence.
- **Infrastructure:** Docker Compose and service configuration.
- **Database:** Scan and finding data models.
- **Frontend/client:** Upload interaction and scan result presentation.

## 10. Conclusion

The architecture separates API request handling, file storage, task queuing, background security analysis, persistent data storage, and report generation.

This design allows the backend and Worker to operate independently while providing clients with access to scan information, security findings, and downloadable JSON and PDF reports.
