# Automated Code Security Scanner

## Objective

The objective of this project is to develop an automated code security scanning system that analyzes uploaded source-code archives and identifies potential security vulnerabilities using Bandit. The system uses an asynchronous architecture to process scans efficiently and provides users with scan statuses, security findings, and downloadable reports.

## Team Members

| Team Member        | GitHub Username                                      | Role                      | Responsibility                                                   |
| ------------------ | ---------------------------------------------------- | ------------------------- | ---------------------------------------------------------------- |
| Chabani Amine      | [@aminech433](https://github.com/aminech433)         | Application Developer     | API development and application functionality                    |
| Mokkedem Hichem      | [@hichemmokkedem](https://github.com/hichemmokkedem)           | Database Engineer         | Database design, schema, and data persistence                    |
| Hammami Ahmed    | [@ahmedha88](https://github.com/ahmedha88) | Containerization Engineer | Dockerfiles and Docker Compose environment                       |
| Zahed Aymen        | [@AymenZahed](https://github.com/AymenZahed)         | CI/CD Engineer            | Automated testing, Jenkins pipeline, GHCR integration, and CI/CD |
| Amrane Abdelhafidh | [@Abdelhafidh-87](https://github.com/Abdelhafidh-87) | Kubernetes Engineer       | Kubernetes manifests, cluster configuration, and deployment      |

## Project Overview

Automated Code Security Scanner is a containerized application built with Python and FastAPI.

Users upload ZIP archives containing source code. The API validates the archive, stores it in MinIO, creates a scan record in PostgreSQL, and adds a scanning job to Redis Streams.

A background worker retrieves the job, downloads the archive, and executes Bandit to identify potential Python security issues. The results and scan status are stored in PostgreSQL.

The application provides a web interface and REST API for interacting with the scanning system.

## Features

- Upload ZIP archives containing source code.
- Validate uploaded archives and enforce file-size limits.
- Process scanning jobs asynchronously.
- Detect potential Python security vulnerabilities using Bandit.
- Store uploaded archives using MinIO.
- Manage scan records and findings using PostgreSQL.
- Use Redis Streams for background job processing.
- Track scan status: `PENDING`, `PROCESSING`, `COMPLETED`, and `FAILED`.
- Retrieve scan findings through the API.
- Download security reports in JSON and PDF formats.
- Run the application using Docker Compose.
- Automate testing and image building with Jenkins.
- Publish versioned Docker images to GitHub Container Registry (GHCR).
- Deploy updated application images to Kubernetes.

## Technology Stack

| Technology              | Purpose                                  |
| ----------------------- | ---------------------------------------- |
| Python                  | Main programming language                |
| FastAPI                 | REST API framework                       |
| Bandit                  | Python security analysis                 |
| PostgreSQL              | Scan and finding storage                 |
| Redis Streams           | Asynchronous job queue                   |
| MinIO                   | Object storage for uploaded archives     |
| Docker                  | Containerization                         |
| Docker Compose          | Local application orchestration          |
| Jenkins                 | CI/CD automation                         |
| GitHub Actions / GitHub | Source control and repository workflows  |
| GHCR                    | Docker image registry                    |
| Kubernetes              | Application deployment and orchestration |
| Pytest                  | Automated testing                        |

## System Architecture

The system consists of two main application components:

1. **API:** Receives uploads, validates archives, stores scan information, and provides endpoints for retrieving results.
2. **Worker:** Processes scanning jobs asynchronously and executes Bandit.

### Architecture Diagram

```mermaid
flowchart TD
    C[Client / Web Interface] --> API[FastAPI API]

    API -->|Store ZIP archive| M[(MinIO)]
    API -->|Create scan record| P[(PostgreSQL)]
    API -->|Enqueue scan job| R[(Redis Streams)]

    R --> W[Background Worker]
    W -->|Download ZIP archive| M
    W --> B[Bandit Security Scanner]
    B -->|Security findings| W

    W -->|Save findings and update status| P

    API -->|Return status, findings and reports| C
```

For more details, see [Backend Architecture](docs/backend/architecture.md).

## Project Structure

```text
automated-code-security-scanner/
│
├── app/
│   ├── routes/
│   └── static/
│
├── worker/
│
├── database/
│
├── api/
│   └── Dockerfile
│
├── tests/
│
├── docs/
│   ├── backend/
│   │   └── architecture.md
│   ├── docker-setup.md
│   └── ci-cd.md
│
├── kubernetes/
│   ├── application/
│   ├── config/
│   ├── database/
│   ├── storage/
│   ├── jenkins-rbac.yaml
│   └── docs/
│       └── kubernetes-setup.md
│
├── docker-compose.yml
├── docker-compose.test.yml
├── Jenkinsfile
├── requirements.txt
├── .env.example
└── README.md
```

## Installation and Usage

### Prerequisites

Make sure the following tools are installed:

- Git
- Docker
- Docker Compose
- Python 3.12 or compatible project environment

### 1. Clone the Repository

```bash
git clone https://github.com/AymenZahed/automated-code-security-scanner.git

cd automated-code-security-scanner
```

### 2. Configure Environment Variables

Create your local environment file:

```bash
cp .env.example .env
```

Review the variables in `.env` and configure the required database, Redis, and MinIO credentials.

**Important:** Replace placeholder credentials before using the application in a shared or production environment. Never commit `.env` or real credentials to Git.

### 3. Start the Application

Build and start the services:

```bash
docker compose up --build -d
```

Check the running containers:

```bash
docker compose ps
```

### 4. Verify the API

Check the health endpoint:

```bash
curl http://localhost:8000/health
```

Expected response:

```json
{
  "status": "ok",
  "message": "Security Scanner API is running."
}
```

### 5. Access the Application

- Web interface: http://localhost:8000/
- API documentation (Swagger): http://localhost:8000/docs

## API Endpoints

The application exposes the following main endpoints:

| Method | Endpoint                       | Description                           |
| ------ | ------------------------------ | ------------------------------------- |
| GET    | `/`                            | Access the web interface              |
| GET    | `/health`                      | Check API health                      |
| POST   | `/scans/upload`                | Upload a ZIP archive and start a scan |
| GET    | `/scans/{scan_id}`             | Retrieve scan information and status  |
| GET    | `/scans/{scan_id}/findings`    | Retrieve security findings            |
| GET    | `/scans/{scan_id}/report/json` | Download the JSON report              |
| GET    | `/scans/{scan_id}/report/pdf`  | Download the PDF report               |

### Upload a ZIP Archive

Example using cURL:

```bash
curl -X POST \
  -F "file=@project.zip" \
  http://localhost:8000/scans/upload
```

The API validates the archive and returns a scan identifier when the upload is accepted.

### Check Scan Status

Replace `<scan_id>` with the identifier returned by the upload endpoint:

```bash
curl http://localhost:8000/scans/<scan_id>
```

### Retrieve Findings

```bash
curl http://localhost:8000/scans/<scan_id>/findings
```

### Download Reports

JSON:

```bash
curl -O http://localhost:8000/scans/<scan_id>/report/json
```

PDF:

```bash
curl -O http://localhost:8000/scans/<scan_id>/report/pdf
```

Reports are available after a scan has completed successfully.

## Docker and Containerization

The application uses Docker to package the API and worker into separate containers.

Docker Compose orchestrates the application services:

- API
- Worker
- PostgreSQL
- Redis
- MinIO
- MinIO initialization service

Persistent Docker volumes are used for application data and storage.

To stop the application:

```bash
docker compose down
```

To stop the application and remove its Compose-managed volumes:

```bash
docker compose down -v
```

**Warning:** The second command deletes persisted data stored in those volumes.

For additional details, see [Docker Setup](docs/docker-setup.md).

## Automated Testing

The project uses Pytest to test application components and their interactions.

The test suite covers areas including:

- API endpoints and upload validation.
- Database operations.
- Redis queue functionality.
- MinIO storage integration.
- Worker processing and retry behavior.
- ZIP archive validation and safety limits.
- Bandit scanning integration.

Run the tests locally using:

```bash
python -m pytest tests/ -v
```

The Jenkins pipeline also runs the tests using an isolated test environment defined in `docker-compose.test.yml`.

Test reports are generated in JUnit XML format.

## CI/CD Pipeline

Jenkins automates the project's continuous integration and continuous delivery process.

The pipeline is defined in the root `Jenkinsfile` and uses a Multibranch Pipeline to execute the appropriate stages based on the branch.

### Pipeline Stages

1. Checkout source code.
2. Resolve the Git commit SHA for image versioning.
3. Install Python dependencies.
4. Start isolated test services.
5. Execute automated tests.
6. Build the API Docker image.
7. Build the Worker Docker image.
8. Run Bandit security checks on the `main` branch.
9. Push Docker images to GHCR on the `main` branch.
10. Deploy updated images to Kubernetes on the `main` branch when deployment is enabled.

### Branch-Based Pipeline Behavior

| Branch           | Automated Tests | Build Images | Bandit | Push to GHCR | Kubernetes Deployment |
| ---------------- | --------------- | ------------ | ------ | ------------ | --------------------- |
| Feature branches | Yes             | Yes          | No     | No           | No                    |
| `dev`            | Yes             | Yes          | No     | No           | No                    |
| `main`           | Yes             | Yes          | Yes    | Yes          | Yes, when enabled     |

### Docker Image Registry

The project uses GitHub Container Registry (GHCR) to store its Docker images.

**API Image:**

[View API Image on GHCR](https://github.com/AymenZahed/automated-code-security-scanner/pkgs/container/security-scanner-api)

**Worker Image:**

[View Worker Image on GHCR](https://github.com/AymenZahed/automated-code-security-scanner/pkgs/container/security-scanner-worker)

Images published by Jenkins are tagged using the full Git commit SHA, providing identifiable versions and traceability to the source code.

### Jenkins Credentials

The pipeline uses Jenkins credentials for:

- `ghcr-credentials`: Authentication for publishing images to GHCR.
- `kubernetes-config`: Kubernetes kubeconfig file used during deployment.

Sensitive credentials are stored in Jenkins rather than hard-coded in the repository.

For more details, see [CI/CD Documentation](docs/ci-cd.md).

## Kubernetes Deployment

The project includes Kubernetes manifests for deploying the application and its supporting services.

The Kubernetes configuration covers:

- Namespace and application configuration.
- Secrets and ConfigMaps.
- PostgreSQL deployment and service.
- Redis deployment and service.
- MinIO storage resources.
- API deployment and service.
- Worker deployment.
- Persistent storage.
- Jenkins deployment permissions.

The Jenkins pipeline can update the API and Worker deployments with the newly published GHCR images.

The Kubernetes deployment is configured to run from the `main` branch when `DEPLOY_ENABLED` is enabled.

For setup instructions, see [Kubernetes Setup](kubernetes/docs/kubernetes-setup.md).

## Configuration

The project uses environment variables for application and service configuration.

| Variable                 | Description                                   |
| ------------------------ | --------------------------------------------- |
| `API_PORT`               | API exposed port                              |
| `MAX_UPLOAD_SIZE_MB`     | Maximum uploaded archive size in MB           |
| `MAX_ZIP_FILES`          | Maximum number of files allowed in an archive |
| `MAX_UNCOMPRESSED_BYTES` | Maximum uncompressed archive size             |
| `POSTGRES_HOST`          | PostgreSQL hostname                           |
| `POSTGRES_PORT`          | PostgreSQL port                               |
| `POSTGRES_DB`            | PostgreSQL database name                      |
| `POSTGRES_USER`          | PostgreSQL username                           |
| `POSTGRES_PASSWORD`      | PostgreSQL password                           |
| `REDIS_HOST`             | Redis hostname                                |
| `REDIS_PORT`             | Redis port                                    |
| `REDIS_PASSWORD`         | Redis password                                |
| `MINIO_ENDPOINT`         | MinIO endpoint                                |
| `MINIO_ROOT_USER`        | MinIO username                                |
| `MINIO_ROOT_PASSWORD`    | MinIO password                                |
| `MINIO_BUCKET`           | MinIO storage bucket                          |

See `.env.example` for the available configuration variables and default local settings.

## Documentation

Additional project documentation:

| Document                                                | Description                                                 |
| ------------------------------------------------------- | ----------------------------------------------------------- |
| [Backend Architecture](docs/backend/architecture.md)    | Application architecture and processing workflow            |
| [Docker Setup](docs/docker-setup.md)                    | Containerization and local environment setup                |
| [CI/CD Documentation](docs/ci-cd.md)                    | Jenkins pipeline, testing, image publishing, and deployment |
| [Kubernetes Setup](kubernetes/docs/kubernetes-setup.md) | Kubernetes configuration and deployment instructions        |

## License

This project was developed as an academic software engineering project.
