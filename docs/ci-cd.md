# CI/CD Pipeline with Jenkins

This document describes the Continuous Integration and Continuous Deployment (CI/CD) pipeline used by the Automated Code Security Scanner project.

The pipeline is implemented using **Jenkins Declarative Pipeline** and is configured as a **Multibranch Pipeline** connected to the GitHub repository.

Jenkins automatically discovers repository branches and executes the pipeline for each branch. GitHub webhooks notify Jenkins when changes are pushed.

GitHub Actions is not used; Jenkins is the project's CI/CD platform.

---

## 1. Pipeline Overview

The pipeline automates the following activities:

1. Check out the source code from GitHub.
2. Identify the current Git commit SHA.
3. Install Python dependencies.
4. Start isolated test services using Docker Compose.
5. Execute automated tests using Pytest.
6. Build the API Docker image.
7. Build the Worker Docker image.
8. Run Bandit security analysis on `main`.
9. Publish Docker images to GitHub Container Registry (GHCR) on `main`.
10. Deploy the new images to Kubernetes on `main`.
11. Clean up isolated test services and archive reports.

The pipeline uses the full Git commit SHA as the Docker image tag. This makes each published image traceable to the source-code revision that produced it.

---

## 2. Branch-Based Pipeline Behaviour

The pipeline uses different conditions depending on the branch.

| Pipeline Stage | `dev` | `main` | Feature branches |
|---|:---:|:---:|:---:|
| Checkout | Yes | Yes | Yes |
| Resolve image tag | Yes | Yes | Yes |
| Install dependencies | Yes | Yes | Yes |
| Start test services | Yes | Yes | Yes |
| Automated tests | Yes | Yes | Yes |
| Build API image | Yes | Yes | Yes |
| Build Worker image | Yes | Yes | Yes |
| Bandit security analysis | No | Yes | No |
| Push images to GHCR | No | Yes | No |
| Deploy to Kubernetes | No | Yes* | No |
| Cleanup | Yes | Yes | Yes |

\* Kubernetes deployment runs on `main` when the `DEPLOY_ENABLED` parameter is enabled.

### Branch responsibilities

- **Feature branches:** Validate changes through automated tests and Docker image builds.
- **dev:** Integrate and validate changes before they reach the main branch. It does not publish images or deploy to Kubernetes.
- **main:** Executes the complete release pipeline, including security analysis, GHCR publishing, and Kubernetes deployment.

A failure in an earlier required stage prevents subsequent stages from executing. For example, failed automated tests prevent image building, publishing, and deployment.

---

## 3. Jenkins Configuration

### 3.1 Required Jenkins Plugins

The Jenkins installation requires the following plugins:

- Pipeline
- Pipeline: Declarative
- Git
- GitHub
- GitHub Branch Source
- Credentials Binding
- JUnit
- Timestamper
- Lockable Resources

The **Lockable Resources** plugin is used to coordinate access to the shared test environment.

### 3.2 Jenkins Agent Requirements

The Jenkins agent must have:

- Git
- Python 3.12
- pip
- Docker Engine
- Docker Compose v2
- kubectl
- Network access to GitHub, GHCR, and the Kubernetes API server

The Jenkins agent must also have permission to execute Docker commands without interactive `sudo`.

Verify the environment with:

```bash
python3.12 --version
docker version
docker compose version
kubectl version --client
```

### 3.3 Concurrency Control

The pipeline uses two mechanisms:

```groovy
disableConcurrentBuilds()
lock('scanner-test-stack')
```

- `disableConcurrentBuilds()` prevents concurrent executions of the same branch job.
- `lock('scanner-test-stack')` prevents different branch jobs from accessing the shared test environment simultaneously.

A lockable resource named `scanner-test-stack` must be configured in Jenkins.

This is important because the test services use fixed host ports. Running multiple test environments simultaneously could cause port conflicts or interfere with test execution.

---

## 4. GitHub Integration

### 4.1 Multibranch Pipeline

The Jenkins job is configured as a Multibranch Pipeline using the repository:

`https://github.com/AymenZahed/automated-code-security-scanner`

Configuration steps:

1. Create a new Jenkins item.
2. Select **Multibranch Pipeline**.
3. Configure GitHub as the branch source.
4. Enter the repository URL.
5. Configure the repository credentials.
6. Save the job.
7. Run **Scan Multibranch Pipeline Now**.

Jenkins discovers the repository branches and creates a separate pipeline job for each eligible branch.

### 4.2 GitHub Webhook

A GitHub webhook is configured to notify Jenkins about repository changes.

Example configuration:

| Setting | Value |
|---|---|
| Payload URL | `https://<jenkins-host>/github-webhook/` |
| Content type | `application/json` |
| Events | Push events |
| Secret | Optional, recommended |

When a developer pushes a change, GitHub sends an event to Jenkins, which triggers the corresponding branch pipeline.

Jenkins must be reachable from GitHub for webhook delivery to work.

---

## 5. Jenkins Credentials

Sensitive credentials are stored in Jenkins Credentials rather than committed to the repository.

| Credential ID | Type | Purpose |
|---|---|---|
| `ghcr-credentials` | Username with password | Authentication to GitHub Container Registry |
| `kubernetes-config` | Secret file | Kubernetes access through kubeconfig |
| Repository credential | Depends on configuration | GitHub repository checkout |

### 5.1 GHCR Credentials

The `ghcr-credentials` credential contains:

- GitHub username.
- Personal Access Token with the required package permissions.

The token requires:

- `write:packages` to publish images.
- `read:packages` when package access requires authentication.

The Jenkins pipeline uses `withCredentials` to access the credential securely during the publishing stage.

### 5.2 Kubernetes Credentials

The `kubernetes-config` credential stores the kubeconfig file used by Jenkins to communicate with the Kubernetes cluster.

The deployment stage loads this file through Jenkins' credentials system and uses it to update the API and Worker deployments in the `scanner` namespace.

Credentials and kubeconfig files must never be committed to Git.

---

## 6. Pipeline Stages

### 6.1 Checkout

Jenkins checks out the exact source-code revision selected by the Multibranch Pipeline.

```groovy
checkout scm
```

This ensures that the pipeline builds the correct branch revision.

### 6.2 Resolve Image Tag

The pipeline obtains the current commit SHA:

```bash
git rev-parse HEAD
```

The full SHA is stored as `IMAGE_TAG` and used when building and publishing Docker images.

Example:

```text
security-scanner-api:<commit-sha>
security-scanner-worker:<commit-sha>
```

Using commit-based tags makes it possible to identify which source-code revision produced an image.

### 6.3 Install Dependencies

The pipeline creates a Python virtual environment and installs project dependencies:

```bash
python3.12 -m venv .venv
. .venv/bin/activate

python -m pip install --upgrade pip
pip install -r requirements.txt
```

This provides an isolated environment for running automated tests and Bandit.

### 6.4 Start Isolated Test Services

The pipeline starts the required test infrastructure using:

```bash
docker compose -f docker-compose.test.yml up -d --wait \
    postgres-test redis-test minio-test

docker compose -f docker-compose.test.yml run --rm minio-test-init
```

The isolated test environment includes:

- PostgreSQL for database testing.
- Redis for queue-related testing.
- MinIO for object-storage testing.

The test services are separated from the normal development environment.

The MinIO initializer is executed separately to ensure that the required test bucket is created before the tests run.

### 6.5 Automated Tests

Pytest executes the automated test suite:

```bash
mkdir -p reports

pytest tests/ -v \
    --junitxml=reports/junit.xml
```

The tests validate the application's main components, including database operations, Redis integration, scan functionality, and worker behaviour.

Jenkins publishes the JUnit XML report so test results can be inspected from the build page.

If tests fail, the pipeline stops before the Docker images are built.

### 6.6 Build API Image

The API Docker image is built using:

```bash
docker build \
    -f api/Dockerfile \
    -t security-scanner-api:${IMAGE_TAG} .
```

### 6.7 Build Worker Image

The Worker Docker image is built using:

```bash
docker build \
    -f worker/Dockerfile \
    -t security-scanner-worker:${IMAGE_TAG} .
```

Both images are built on all discovered branches. However, only the `main` branch publishes them to GHCR.

### 6.8 Security Analysis with Bandit

This stage runs only on the `main` branch.

```bash
bandit -r app worker -ll -ii \
    -f json \
    -o reports/bandit.json
```

Bandit performs static security analysis on the Python application and worker code.

The options select medium-or-higher severity and confidence findings.

The report is saved as:

```text
reports/bandit.json
```

If Bandit returns a failure, the pipeline does not continue to image publishing or deployment.

### 6.9 Push Images to GHCR

This stage runs only on `main`.

Jenkins authenticates to GitHub Container Registry using the `ghcr-credentials` credential.

The images are tagged and pushed using the commit SHA:

```text
ghcr.io/aymenzahed/security-scanner-api:<commit-sha>
ghcr.io/aymenzahed/security-scanner-worker:<commit-sha>
```

The pipeline publishes both custom application images.

No `latest` or floating `main` image tag is published by this pipeline. The commit SHA provides an identifiable version for each image.

Published packages:

- API: https://github.com/AymenZahed/automated-code-security-scanner/pkgs/container/security-scanner-api
- Worker: https://github.com/AymenZahed/automated-code-security-scanner/pkgs/container/security-scanner-worker

### 6.10 Deploy to Kubernetes

The deployment stage runs only when both conditions are true:

- The current branch is `main`.
- `DEPLOY_ENABLED` is enabled.

The parameter is defined in the Jenkinsfile:

```groovy
booleanParam(
    name: 'DEPLOY_ENABLED',
    defaultValue: true,
    description: 'Enable Kubernetes deployment on main only'
)
```

Jenkins loads the `kubernetes-config` credential and checks access to the `scanner` namespace.

It then updates the API and Worker deployments to use the newly published commit-SHA images.

API deployment:

```bash
kubectl set image deployment/scanner-api \
    api=ghcr.io/aymenzahed/security-scanner-api:${IMAGE_TAG} \
    -n scanner
```

Worker deployment:

```bash
kubectl set image deployment/scanner-worker \
    worker=ghcr.io/aymenzahed/security-scanner-worker:${IMAGE_TAG} \
    -n scanner
```

Finally, Jenkins waits for both deployments to complete their rollouts:

```bash
kubectl rollout status deployment/scanner-api \
    -n scanner --timeout=180s

kubectl rollout status deployment/scanner-worker \
    -n scanner --timeout=180s
```

If the Kubernetes connection or rollout fails, the deployment stage fails and Jenkins reports the pipeline failure.

### 6.11 Cleanup and Reports

The `post { always { ... } }` section executes cleanup after the pipeline, whether it succeeds or fails.

```bash
docker compose -f docker-compose.test.yml \
    down -v --remove-orphans || true
```

This removes the isolated test containers, network, and volumes.

Jenkins also publishes and archives the available reports:

- `reports/junit.xml`
- `reports/bandit.json`

The cleanup is best-effort so that a cleanup problem does not hide the original test or deployment failure.

---

## 7. Local Testing

The same test environment can be started locally before pushing changes.

### 7.1 Start Test Services

```bash
docker compose -f docker-compose.test.yml up -d --wait \
    postgres-test redis-test minio-test

docker compose -f docker-compose.test.yml run --rm minio-test-init
```

### 7.2 Configure Environment Variables

Use the test credentials and connection settings defined in the Jenkinsfile and `docker-compose.test.yml`.

Do not reuse these test credentials in production.

### 7.3 Run Automated Tests

```bash
python3.12 -m venv .venv
. .venv/bin/activate

pip install -r requirements.txt

mkdir -p reports

pytest tests/ -v \
    --junitxml=reports/junit.xml
```

### 7.4 Run Bandit Locally

```bash
bandit -r app worker -ll -ii \
    -f json \
    -o reports/bandit.json
```

### 7.5 Build Docker Images Locally

```bash
docker build -f api/Dockerfile \
    -t security-scanner-api:local .

docker build -f worker/Dockerfile \
    -t security-scanner-worker:local .
```

### 7.6 Stop Test Services

```bash
docker compose -f docker-compose.test.yml down -v --remove-orphans
```

---

## 8. Verification

The following commands can be used to verify the pipeline and its deployment.

### 8.1 Verify Jenkins Build

Check the Jenkins Multibranch Pipeline page and confirm:

- The expected branch was discovered.
- The build completed successfully.
- Automated tests passed.
- The expected branch-specific stages executed.
- JUnit and Bandit reports are available when applicable.

### 8.2 Verify GHCR Images

Check the published packages in GitHub:

- [Security Scanner API package](https://github.com/AymenZahed/automated-code-security-scanner/pkgs/container/security-scanner-api)
- [Security Scanner Worker package](https://github.com/AymenZahed/automated-code-security-scanner/pkgs/container/security-scanner-worker)

A published image can be pulled using its commit SHA:

```bash
docker pull ghcr.io/aymenzahed/security-scanner-api:<commit-sha>

docker pull ghcr.io/aymenzahed/security-scanner-worker:<commit-sha>
```

Replace `<commit-sha>` with the actual tag published by Jenkins.

### 8.3 Verify Kubernetes Deployment

Check the deployments:

```bash
kubectl get deployments -n scanner
```

Check the pods:

```bash
kubectl get pods -n scanner
```

Inspect the deployed image references:

```bash
kubectl get deployments -n scanner \
    -o jsonpath='{range .items[*]}{.metadata.name}{" -> "}{.spec.template.spec.containers[0].image}{"\n"}{end}'
```

Check rollout status:

```bash
kubectl rollout status deployment/scanner-api -n scanner

kubectl rollout status deployment/scanner-worker -n scanner
```

The API and Worker should become ready and use the image tag associated with the successful Jenkins build.

A successful rollout confirms deployment status; application functionality should additionally be checked through the API and a real scan.

---

## 9. Troubleshooting

| Problem | Possible cause | Recommended check |
|---|---|---|
| `python3.12: not found` | Python 3.12 is missing from the Jenkins agent | Verify the Python installation and PATH |
| Docker permission denied | Jenkins user cannot access Docker | Check Docker socket permissions and group membership |
| Docker Compose command fails | Docker Compose v2 is unavailable | Run `docker compose version` |
| Port already allocated | Another service is using a test port | Inspect running containers and services |
| Test services are unavailable | PostgreSQL, Redis, or MinIO failed to start | Inspect Compose status and service logs |
| MinIO initialization fails | MinIO is not ready or bucket initialization failed | Check MinIO logs and initializer output |
| Pytest fails | Application defect or incorrect test configuration | Inspect the Jenkins test output and JUnit report |
| Bandit fails | Security findings were detected | Inspect `reports/bandit.json` |
| GHCR authentication fails | Invalid credentials or insufficient token permissions | Check `ghcr-credentials` |
| GHCR push fails | Package permissions or registry access issue | Verify package permissions and Jenkins logs |
| Kubernetes connection fails | Invalid kubeconfig or inaccessible cluster | Check `kubernetes-config` and cluster connectivity |
| Kubernetes rollout fails | New image cannot start or deployment is unhealthy | Inspect pod status, events, and container logs |
| Builds wait for the lock | Another branch is using the shared test stack | Check the `scanner-test-stack` resource |

---

## 10. Security Considerations

The CI/CD implementation follows these security practices:

- Credentials are stored in Jenkins Credentials.
- GHCR authentication uses Jenkins credential binding.
- Kubernetes access uses a Jenkins secret-file credential.
- Docker images use commit-SHA tags for traceability.
- Bandit performs static security analysis on the `main` branch.
- Failed tests or security checks prevent later release stages.
- Test services use an isolated Docker Compose environment.
- Kubernetes credentials and secret files must not be committed to Git.
- Tokens and passwords must never be printed in pipeline logs or included in documentation.

---

## 11. Summary

The Jenkins pipeline automates the project's testing, Docker image building, security analysis, image publishing, and Kubernetes deployment.

Feature branches and `dev` validate code through automated tests and Docker builds. The `main` branch performs the additional security and release stages, publishes versioned images to GHCR, and deploys the new images to Kubernetes when deployment is enabled.

This workflow provides a repeatable process for validating changes and delivering application updates.