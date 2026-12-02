# Automated Code Security Scanner

## Overview

Automated Code Security Scanner is a platform that analyzes source-code archives to identify potential security issues.

Users upload ZIP archives containing Python source code. The application processes scanning tasks asynchronously using Bandit and generates detailed security reports.

## Main Features

- Source-code archive upload.
- Automated security scanning using Bandit.
- Asynchronous scanning with Redis.
- Scan status tracking.
- Security findings management.
- PDF/JSON report generation.

## Technology Stack

| Component | Technology |
|---|---|
| Backend API | Python, FastAPI |
| Security Scanner | Bandit |
| Database | PostgreSQL |
| Task Queue | Redis |
| Object Storage | MinIO (optional) |
| Containerization | Docker |
| CI/CD | Jenkins |
| Orchestration | Kubernetes |
| Testing | Pytest |

## Project Architecture

The application consists of two main services:

- **API Service:** Handles archive uploads, scan requests and result retrieval.
- **Scanning Worker:** Processes background tasks, runs Bandit and generates reports.

PostgreSQL stores scan information and findings. Redis manages background tasks.

## Team Members

| Student | Role | GitHub |
|---|---|---|
| Student 1 | Application Developer | TBD |
| Student 2 | Database Engineer | TBD |
| Student 3 | Containerization Engineer | TBD |
| Student 4 | CI/CD Engineer | TBD |
| Student 5 | Kubernetes Engineer | TBD |

## Project Structure

```text
api/
worker/
database/
storage/
tests/
kubernetes/
docs/
.github/
```

## Project Status

Currently under development as part of the DevOps and Cloud Computing practical project.