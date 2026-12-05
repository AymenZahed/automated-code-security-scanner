# Automated Code Security Scanner

## Project Architecture

## 1. Project Overview

The Automated Code Security Scanner is a system designed to receive
source-code archives, run security analysis asynchronously, and make
scan results available through a REST API.

The project is organized into independent components: a FastAPI backend,
a background Worker, PostgreSQL, Redis, and MinIO. This separation keeps
API requests responsive while security analysis runs in the background.

## 2. High-Level Architecture

``` text
                    +----------------------+
                    |   Client / Frontend  |
                    | Upload ZIP / View    |
                    | scan status/results  |
                    +----------+-----------+
                               |
                         HTTP REST API
                               |
                    +----------v-----------+
                    |    FastAPI Backend  |
                    | - API routes        |
                    | - Upload validation |
                    | - Scan management   |
                    +---+---------+----+---+
                        |         |    |
              Scan data |         |    | Uploaded archives
                        |         |    |
              +---------v--+  +---v----v---+
              | PostgreSQL |  |   MinIO    |
              | scans      |  | ZIP files  |
              | findings   |  |            |
              +------------+  +------------+
                        |
                        | Task metadata / status
                        |
                    +---v------------------+
                    |        Redis         |
                    | Background task queue|
                    +----------+-----------+
                               |
                         Consume task
                               |
                    +----------v-----------+
                    |   Background Worker  |
                    | - Get source archive |
                    | - Run security tools |
                    | - Collect findings  |
                    | - Update scan status |
                    +----------------------+
                               |
                               +---- Save findings/status
                                     in PostgreSQL
```

## 3. Main Components and Responsibilities

### 3.1 Client / Frontend

The client interacts with the backend through HTTP requests.

Responsibilities: - Submit a source-code ZIP archive. - Receive the scan
identifier. - Check scan status. - Retrieve security findings when the
scan is complete.

### 3.2 FastAPI Backend

FastAPI exposes the REST API and coordinates scan creation.

Responsibilities: - Receive HTTP requests. - Validate uploaded archives
and request data. - Create scan records. - Store uploaded archives in
MinIO. - Enqueue scan jobs through Redis. - Provide scan status and
findings to clients. - Handle API errors and return appropriate HTTP
responses.

The backend should not perform long-running security analysis inside the
upload request. It delegates that work to the Worker.

### 3.3 Background Worker

The Worker processes security scans outside the API request/response
cycle.

Responsibilities: - Consume scan jobs from the queue. - Retrieve the
source archive from MinIO. - Run the configured security analysis
tools. - Collect and normalize findings. - Save findings in
PostgreSQL. - Update the scan status to `PROCESSING`, `COMPLETED`, or
`FAILED`.

### 3.4 PostgreSQL

PostgreSQL is the persistent relational database.

Responsibilities: - Store scan metadata. - Store security findings. -
Maintain the relationship between a scan and its findings. - Store
status and timestamps.

Main entities: - `scans`: one record for each submitted scan. -
`findings`: security issues detected during a scan.

A scan can have zero or many findings.

### 3.5 Redis

Redis supports asynchronous communication between the backend and
Worker.

Responsibilities: - Hold queued scan jobs. - Allow the Worker to
retrieve pending jobs. - Support background task processing.

Redis is used for task coordination; PostgreSQL remains the persistent
application database.

### 3.6 MinIO

MinIO provides object storage for uploaded source-code archives.

Responsibilities: - Store ZIP archives. - Keep file contents separate
from relational scan metadata. - Allow the Worker to retrieve an archive
for analysis.

PostgreSQL stores archive metadata or its storage key, rather than the
ZIP file contents themselves.

## 4. Main Scan Workflow

1.  The client sends a ZIP archive to `POST /scans/upload`.
2.  FastAPI checks the request and validates the uploaded file.
3.  FastAPI stores the archive in MinIO.
4.  FastAPI creates a scan record in PostgreSQL with status `PENDING`.
5.  FastAPI enqueues a scan job in Redis.
6.  The Worker receives the job and changes the status to `PROCESSING`.
7.  The Worker retrieves the archive from MinIO and performs security
    analysis.
8.  The Worker stores detected findings in PostgreSQL.
9.  The Worker updates the scan status to `COMPLETED`.
10. If processing fails, the Worker records the failure and sets the
    status to `FAILED`.
11. The client uses the API to retrieve the scan status and findings.

## 5. Initial REST API Contract

The following endpoints define the initial API contract. An endpoint
listed here is part of the planned interface; it is not necessarily
implemented yet.

  Method   Endpoint                      Purpose
  -------- ----------------------------- ----------------------------------------
  `GET`    `/health`                     Check whether the API is available
  `POST`   `/scans/upload`               Upload a ZIP archive and create a scan
  `GET`    `/scans/{scan_id}`            Retrieve scan information and status
  `GET`    `/scans/{scan_id}/findings`   Retrieve findings for a scan

### 5.1 Health Check

Request:

``` http
GET /health
```

Example response:

``` json
{
  "status": "healthy"
}
```

### 5.2 Upload a Scan

Request:

``` http
POST /scans/upload
Content-Type: multipart/form-data
```

Form field: - `file`: ZIP archive containing the source code.

Example response:

``` json
{
  "scan_id": "generated-uuid",
  "filename": "project.zip",
  "status": "PENDING",
  "message": "Scan uploaded successfully"
}
```

### 5.3 Retrieve Scan Information

Request:

``` http
GET /scans/{scan_id}
```

Example response:

``` json
{
  "scan_id": "generated-uuid",
  "filename": "project.zip",
  "status": "PROCESSING",
  "created_at": "2026-12-05T10:00:00Z"
}
```

### 5.4 Retrieve Scan Findings

Request:

``` http
GET /scans/{scan_id}/findings
```

Example response:

``` json
{
  "scan_id": "generated-uuid",
  "findings": []
}
```

## 6. Scan Status Lifecycle

A scan uses the following statuses:

  Status         Meaning
  -------------- ----------------------------------------------------
  `PENDING`      The scan was created and is waiting for processing
  `PROCESSING`   The Worker is analyzing the source code
  `COMPLETED`    The analysis finished successfully
  `FAILED`       The analysis could not be completed

Typical lifecycle:

``` text
PENDING ---> PROCESSING ---> COMPLETED
                  |
                  +--------> FAILED
```

## 7. Proposed Project Directory Structure

``` text
automated-code-security-scanner/
│
├── app/                              # FastAPI Backend
│   ├── __init__.py                  # Marks app as a Python package
│   ├── main.py                      # FastAPI application entry point
│   ├── database.py                  # Database connection and session management
│   │
│   ├── routes/                      # REST API endpoints
│   │   ├── __init__.py              # Marks routes as a Python package
│   │   └── scans.py                 # Scan upload and scan-related endpoints
│   │
│   ├── models/                      # SQLAlchemy database models
│   │   ├── __init__.py              # Exports database models
│   │   ├── scan.py                  # Scan database model
│   │   └── finding.py               # Security finding database model
│   │
│   └── services/                    # Backend business logic
│       └── __init__.py              # Marks services as a Python package
│
├── worker/                          # Background Worker
│   ├── worker.py                    # Processes background scan jobs
│   └── tasks/                       # Background task implementations
│
├── tests/                           # Automated tests
│   ├── __init__.py                  # Marks tests as a Python package
│   └── test_api.py                  # Tests FastAPI endpoints
│
├── uploads/                         # Stores uploaded ZIP archives
│
├── docs/                            # Project documentation
│   ├── backend/                     # Backend documentation
│   │   └── architecture.md          # Backend architecture documentation
│   ├── git-workflow.md              # Git branching and collaboration workflow
│   └── Kubernetes/                  # Kubernetes documentation
│       └── kubernetes-setup.md      # Kubernetes deployment configuration guide
│
├── .github/                         # GitHub repository configuration
│   └── pull_request_template.md     # Default Pull Request template
│
├── Jenkinsfile                      # Jenkins CI/CD pipeline definition
├── requirements.txt                 # Python project dependencies
├── .env.example                     # Example environment configuration (planned)
├── .gitignore                       # Files and directories excluded from Git
├── README.md                        # Project introduction and setup instructions
└── LICENSE                          # Project license
```
This is a proposed logical structure. Directories and files should be
added when their corresponding implementation work begins.

## 8. Component Interaction Summary

  -----------------------------------------------------------------------
  Component               Receives                Produces / Does
  ----------------------- ----------------------- -----------------------
  Client                  API responses           Uploads archives and
                                                  requests scan data

  FastAPI                 Client HTTP requests    Validates requests,
                                                  creates scans, enqueues
                                                  jobs

  PostgreSQL              Scan and finding        Persistent scan data
                          records                 

  MinIO                   Uploaded ZIP archives   Stored archives
                                                  available to the Worker

  Redis                   Scan job messages       Queued jobs for the
                                                  Worker

  Worker                  Queued jobs and source  Security findings and
                          archives                scan status updates
  -----------------------------------------------------------------------

## 9. Configuration and Environment

Services should be configured through environment variables rather than
hard-coded credentials.

The `.env.example` file can document the required variable names, such
as: - `DATABASE_URL` - `REDIS_URL` - MinIO endpoint and access
configuration

The real `.env` file contains local configuration and secrets. It must
not be committed to the repository.

## 10. Development Responsibilities and Boundaries

-   **Backend:** API endpoints, upload validation, scan coordination,
    and communication with storage, database, and task queue.
-   **Worker:** asynchronous security analysis and result persistence.
-   **Infrastructure:** Docker Compose services and their configuration.
-   **Database:** schema and data relationships shared with the backend
    and Worker.
-   **Frontend/client:** interaction with the REST API and presentation
    of scan status and findings.

The API contract, database schema, and task message format should be
agreed upon by the team so that components can be developed
independently.

## 11. Conclusion

The architecture separates HTTP request handling, background security
analysis, relational data, task queuing, and file storage.

This modular design provides a foundation for parallel team development
and allows each component to evolve independently while communicating
through clearly defined interfaces.