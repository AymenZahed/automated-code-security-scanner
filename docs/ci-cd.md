# CI/CD with Jenkins

This document describes the Jenkins pipeline for the Automated Code Security Scanner and the manual configuration required to run it.

The pipeline is defined in the repository root `Jenkinsfile` using Jenkins Declarative Pipeline syntax. It is intended to run as a Jenkins **Multibranch Pipeline** connected to GitHub through a webhook.

No GitHub Actions workflow is used. Jenkins is the CI/CD platform for this project.

---

## 1. Branch behaviour

| Stage | `dev` | `main` | `feat/Automated-Testing` (temporary) |
|---|---|---|---|
| Checkout | yes | yes | yes |
| Resolve Git commit SHA for the image tag | yes | yes | yes |
| Install Python dependencies | yes | yes | yes |
| Start isolated test services | yes | yes | yes |
| Run pytest + publish JUnit | yes | yes | yes |
| Bandit security check | no | yes | no |
| Build API image | yes | yes | yes |
| Build Worker image | yes | yes | yes |
| Push images to GHCR | no | yes | no |
| Deployment stage | no | reserved / disabled | no |

- `dev` validates the application and produces local Docker images only. It never authenticates to GHCR, pushes images, or deploys.
- `main` runs the complete pipeline. If pytest or Bandit fails, the build stops and the push and deployment stages do not run.
- `feat/Automated-Testing` is temporarily allowed to run the common test and Docker build stages so the feature branch is validated before merge. Remove it from the `Jenkinsfile` stage conditions and the cleanup guard once the branch is merged.
- Docker image tags use the full Git commit SHA (`git rev-parse HEAD`). The same SHA is used for the local image and the GHCR image, which makes published images immutable and traceable.
- Branches other than `dev`, `main`, and the temporary feature branch do not run the isolated test or build stages.

### 1.1 Verified runs

| Branch | Build | Commit | Result | Evidence |
|---|---|---|---|---|
| `feat/Automated-Testing` | #4 | `4d525b7` | SUCCESS | 56 tests passed; API/worker images built as `:<sha>`; Bandit/GHCR/Deploy skipped as expected |
| `dev` | #2 | `43c5211` | SUCCESS | 56 tests passed; API/worker images built as `:<sha>`; Bandit/GHCR/Deploy skipped as expected |

The lock `scanner-test-stack` was acquired and released in both builds, and the isolated test services were cleaned up. The current `main` build (#1) predates this pipeline, so the `main`-only Bandit and GHCR stages still need a fresh `main` build. The latest `dev` merge (`1e70b88`, Kubernetes) also needs a rebuild to be covered by the current pipeline.

---

## 2. Jenkins prerequisites

### 2.1 Jenkins plugins

Install at least:

- **Pipeline** (`workflow-aggregator`) and **Pipeline: Declarative**
- **Git**
- **GitHub** and **GitHub Branch Source**
- **Multibranch Pipeline** support (included with the Git/GitHub plugins)
- **Credentials Binding**
- **JUnit**
- **Timestamper**
- **Lockable Resources**
- **Docker Pipeline** (optional, useful for Docker-related steps)
- **Workspace Cleanup** (optional)

Create a lockable resource named `scanner-test-stack` under **Manage Jenkins → System → Lockable Resources**. The pipeline acquires this lock for the entire build, so builds from `dev`, `main`, and the temporary feature branch cannot use the isolated stack at the same time. This is required because each branch is a separate Multibranch Pipeline job; `disableConcurrentBuilds()` alone only serializes builds of the same job.

### 2.2 Jenkins agent tools

The agent that runs the job must have:

- `git`
- `python3.12` and `pip` (the `Jenkinsfile` sets `PYTHON = 'python3.12'`; the runtime images still use `python:3.11-slim`)
- Docker Engine
- Docker Compose v2 (`docker compose`, not the legacy `docker-compose`)
- Network access to GitHub and `ghcr.io`
- Free local ports `5433`, `6380`, `9002`, and `9003` for the isolated test services

The test stack uses fixed host ports, so only one build may use the stack on an agent at a time. The pipeline uses `lock('scanner-test-stack')` to serialize all branches of this Multibranch Pipeline. `disableConcurrentBuilds()` is kept as an extra guard against duplicate builds of the same branch. Do not use the same `scanner-test` Compose project or ports from another job at the same time unless that job also takes the same lock.

The agent user must be allowed to run Docker without interactive `sudo`. Verify on the agent:

```bash
python3.12 --version
docker version
docker compose version
docker run --rm hello-world
```

If Docker returns a permission error, add the Jenkins user to the Docker group and restart Jenkins:

```bash
sudo usermod -aG docker jenkins
sudo systemctl restart jenkins
```

### 2.3 Python version

The pipeline explicitly creates the virtual environment with `python3.12` (`PYTHON` in the `Jenkinsfile`). The verified Jenkins runs used Python 3.12.3. If `python3.12` is not installed, the `Install Dependencies` stage fails with `python3.12: not found`; install it on the agent or change `PYTHON` deliberately. The runtime images are still built from `python:3.11-slim`; CI tests therefore run on 3.12 while the images run on 3.11, and both paths were verified.

---

## 3. Connect GitHub to Jenkins

1. In Jenkins, create a credential for repository access (for example a GitHub username plus a Personal Access Token, or a GitHub App).
2. Create a new item: **Multibranch Pipeline**.
3. Add a **GitHub** branch source with the repository URL:
   `https://github.com/AymenZahed/automated-code-security-scanner`
4. Select the repository credential.
5. Keep the default branch discovery unless the team wants pull-request builds as well.
6. Save the job and run **Scan Multibranch Pipeline Now**. Jenkins discovers `dev`, `main`, and other branches.

### 3.1 GitHub webhook

In the GitHub repository settings, add a webhook:

- **Payload URL:** `https://<jenkins-host>/github-webhook/`
- **Content type:** `application/json`
- **Events:** `push` and `pull_request` (the pull-request event is only needed if PR builds are enabled)
- **Secret:** optional but recommended; configure the same secret in Jenkins if used

A push to `dev` or `main` triggers the corresponding branch job. Jenkins must be reachable from GitHub; for a local installation this usually means a tunnel or a publicly reachable Jenkins URL.

---

## 4. Required Jenkins credentials

| Credential ID | Type | Purpose |
|---|---|---|
| `ghcr-credentials` | Username with password | GitHub username and a Personal Access Token used for `docker login ghcr.io` |
| Repository credential (name is team-defined) | Username with password, or GitHub App | Used by the Multibranch Pipeline to clone the repository |

The GHCR token needs package permissions:

- `read:packages`
- `write:packages`

The repository credential needs repository read access. Do not use a real token in this document or in the `Jenkinsfile`. The Jenkinsfile only references credential IDs and never prints the token.

The verified Multibranch job used `ghcr-credentials` for SCM checkout. This works, but a dedicated repository credential is recommended so package-publishing credentials are not reused for repository access.

Create `ghcr-credentials` under **Manage Jenkins → Credentials → System → Global credentials**:

- **Kind:** Username with password
- **ID:** `ghcr-credentials`
- **Username:** GitHub username
- **Password:** the Personal Access Token

The `GHCR_OWNER` parameter controls the GHCR namespace. It defaults to `aymenzahed` and must be the lowercase GitHub owner or organization.

---

## 5. Pipeline stages

### 5.1 Checkout

Checks out the exact revision selected by the Multibranch Pipeline (`checkout scm`).

### 5.2 Resolve Image Tag

Runs `git rev-parse HEAD` and exports the full commit SHA as `IMAGE_TAG`. All image builds and GHCR pushes use this tag.

### 5.3 Install Dependencies (`dev`, `main`, `feat/Automated-Testing`)

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
```

The virtual environment is removed and recreated so a reused agent does not run tests against stale packages.

### 5.4 Start Isolated Test Services (`dev`, `main`, `feat/Automated-Testing`)

```bash
docker compose -p scanner-test -f docker-compose.test.yml down -v --remove-orphans
docker compose -p scanner-test -f docker-compose.test.yml up -d --wait postgres-test redis-test minio-test
docker compose -p scanner-test -f docker-compose.test.yml up minio-test-init
```

This uses a dedicated Compose project named `scanner-test`, separate ports, and separate volumes. It does not touch development containers or development volumes.

The long-running services are started with `--wait`. The one-shot `minio-test-init` service is started separately afterwards, so its exit code is checked explicitly. Waiting on it with `--wait` would make Compose report a failure even when the initializer exits successfully.

Because the stack binds fixed host ports, the pipeline acquires the shared `scanner-test-stack` lock for the entire build. This serializes `dev`, `main`, and `feat/Automated-Testing` Multibranch jobs, not just repeated builds of one job. The stack startup, test execution, and cleanup therefore run atomically with respect to other builds using the same lock.

### 5.5 Automated Tests (`dev`, `main`, `feat/Automated-Testing`)

```bash
.venv/bin/pytest tests/ -v --junitxml=reports/junit.xml
```

The JUnit XML report is published in the Jenkins build page and archived. A failing test fails the pipeline, so later stages do not run.

### 5.6 Security Check (`main` only)

```bash
.venv/bin/bandit -r app worker -ll -ii -f json -o reports/bandit.json
```

The policy is **medium or higher severity** and **medium or higher confidence**. Bandit is not wrapped in `|| true`; findings fail the build and prevent image publication. The JSON report is archived.

### 5.7 Build API Image (`dev`, `main`, `feat/Automated-Testing`)

```bash
docker build -f api/Dockerfile \
    --build-arg GIT_COMMIT=<git-sha> \
    --build-arg BUILD_DATE=<iso8601> \
    -t security-scanner-api:<git-sha> .
```

The build args are written into the OCI label `org.opencontainers.image.revision`, which makes every image traceable back to its commit.

### 5.8 Build Worker Image (`dev`, `main`, `feat/Automated-Testing`)

```bash
docker build -f worker/Dockerfile \
    --build-arg GIT_COMMIT=<git-sha> \
    --build-arg BUILD_DATE=<iso8601> \
    -t security-scanner-worker:<git-sha> .
```

### 5.9 Push Images to GHCR (`main` only)

The stage authenticates with the `ghcr-credentials` credential and pushes, for **both** images with the same tag:

- `ghcr.io/<owner>/security-scanner-api:<git-sha>` / `ghcr.io/<owner>/security-scanner-worker:<git-sha>` — immutable commit SHA, the reference for releases
- `ghcr.io/<owner>/security-scanner-api:main` / `ghcr.io/<owner>/security-scanner-worker:main` — movable branch tag, consumed by `kubernetes/application/*.yaml` so a cluster can pull a published image without editing YAML

It runs only after checkout, dependency installation, tests, Bandit, and both image builds succeed. The token is passed to `docker login` through standard input and is not printed.

### 5.10 Deployment (`main` only, reserved)

The deployment stage is a placeholder for Student 5's Kubernetes work. It is disabled by default through the `DEPLOY_ENABLED` boolean parameter and does not contain Kubernetes commands yet.

### 5.11 Cleanup

The pipeline `post { always }` block runs cleanup for the branches allowed to start the isolated stack (`dev`, `main`, and `feat/Automated-Testing`):

```bash
docker compose -p scanner-test -f docker-compose.test.yml down -v --remove-orphans
```

Cleanup runs while the `scanner-test-stack` lock is still held, so it cannot remove another build's services. Branches that are not allowed to start the stack do not run Docker cleanup. The command is idempotent and best-effort, so it is safe even if the build fails before the stack starts. This removes only the isolated `scanner-test` containers, network, and volumes. Reports are archived before the build finishes.

---

## 6. Local test environment

The isolated test stack is defined in `docker-compose.test.yml`:

| Service | Host port | Credentials | Database / bucket |
|---|---|---|---|
| PostgreSQL | `5433` | `scanner_test` / `test-db-password` | `scanner_test` |
| Redis | `6380` | password `test-redis-password` | database `0` |
| MinIO | `9002` (API), `9003` (console) | `minioadmin` / `test-minio-password` | `scanner-test` |

These are local test-only credentials. They are not production credentials and are not used for GHCR.

The support images are pinned to the same versions as `docker-compose.yml` — `postgres:16.16-alpine`,
`redis:7.4.12-alpine` and `pgsty/minio:RELEASE.2026-08-04T00-00-00Z` — so CI never depends on a floating tag.

### 6.1 Start the test services

```bash
docker compose -p scanner-test -f docker-compose.test.yml up -d --wait postgres-test redis-test minio-test
docker compose -p scanner-test -f docker-compose.test.yml up minio-test-init
docker compose -p scanner-test -f docker-compose.test.yml ps
```

`minio-test-init` should exit with code `0` after creating the bucket. It is run separately from the `--wait` command because Compose treats a one-shot container that exits as a wait failure, even when the exit code is `0`.

### 6.2 Configure the test environment

```bash
export POSTGRES_HOST=127.0.0.1
export POSTGRES_PORT=5433
export POSTGRES_USER=scanner_test
export POSTGRES_PASSWORD=test-db-password
export POSTGRES_DB=scanner_test
export DATABASE_URL=postgresql://scanner_test:test-db-password@127.0.0.1:5433/scanner_test

export REDIS_HOST=127.0.0.1
export REDIS_PORT=6380
export REDIS_PASSWORD=test-redis-password
export REDIS_URL=redis://:test-redis-password@127.0.0.1:6380/0

export MINIO_ENDPOINT=127.0.0.1:9002
export MINIO_ROOT_USER=minioadmin
export MINIO_ROOT_PASSWORD=test-minio-password
export MINIO_BUCKET=scanner-test
export MINIO_SECURE=false
```

### 6.3 Run the tests

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
mkdir -p reports
.venv/bin/pytest tests/ -v --junitxml=reports/junit.xml
```

Run only the worker tests:

```bash
.venv/bin/pytest tests/test_worker.py -v
```

Run the security check locally:

```bash
.venv/bin/bandit -r app worker -ll -ii -f json -o reports/bandit.json
```

### 6.4 Build the images locally

```bash
docker build -f api/Dockerfile -t security-scanner-api:local .
docker build -f worker/Dockerfile -t security-scanner-worker:local .
```

### 6.5 Stop and remove the test services

```bash
docker compose -p scanner-test -f docker-compose.test.yml down -v --remove-orphans
```

---

## 7. GHCR publishing

Publishing happens only on `main`, after all required checks pass.

1. Jenkins logs in with the `ghcr-credentials` credential.
2. Both local images are tagged with the full Git commit SHA.
3. Both images are pushed to GitHub Container Registry.
4. The login session is closed in the stage's `post` block.

Verify a published image from any machine with access:

```bash
docker pull ghcr.io/<owner>/security-scanner-api:<git-sha>
docker manifest inspect ghcr.io/<owner>/security-scanner-api:<git-sha>
```

The package can also be inspected in the GitHub repository's **Packages** section. If a package is private, the pulling user or cluster needs appropriate package read access.

The pipeline does not push a `latest` tag. Releases and pinned deployments must reference the immutable commit SHA; only the Kubernetes manifests use the movable `main` branch tag (with `imagePullPolicy: Always` so a cached image is never reused), and it can be replaced at any time with `kubectl set image ...=<git-sha>`.

---

## 8. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `python3.12: not found` | Agent missing Python 3.12 | Install `python3.12` on the agent or deliberately change `PYTHON` in the Jenkinsfile |
| `permission denied ... docker.sock` | Jenkins user is not in the Docker group | Add `jenkins` to `docker`, restart Jenkins, re-run |
| `unknown flag: --wait` | Docker Compose v1 or old Compose v2 | Upgrade to a current Docker Compose v2 plugin |
| `port is already allocated` on `5433`, `6380`, `9002`, or `9003` | Development stack or another job is using the ports | Stop the conflicting stack; make sure other jobs take the `scanner-test-stack` lock; or use a dedicated agent |
| Lock acquisition fails for `scanner-test-stack` | Lockable Resources plugin is missing, or the resource is disabled/reserved | Install the plugin and create or enable `scanner-test-stack` under **Manage Jenkins → System → Lockable Resources** |
| `Connection refused` to PostgreSQL, Redis, or MinIO in tests | Test services are not healthy | Check `docker compose -p scanner-test ... ps` and the service logs |
| MinIO reports `MINIO_ROOT_PASSWORD is not configured` | Environment variables are missing in the shell or Jenkins job | Export the test variables or check the pipeline `environment` block |
| Tests pass locally but fail in Jenkins | Jenkins is not using the isolated services or is missing environment variables | Compare the pipeline `environment` block with section 6.2 |
| `junit` report not found | Pytest did not run or wrote to a different path | Confirm `reports/junit.xml` exists; check the test stage log |
| Bandit fails with findings | The code contains medium+ severity/confidence issues | Read `reports/bandit.json`; fix the issue or add a justified `# nosec` comment |
| `denied: permission_denied` from GHCR | Token lacks `write:packages` or the package is restricted | Recreate the PAT with the required scopes and update `ghcr-credentials` |
| GHCR push skipped on `dev` | Expected behaviour | Images are published only from `main` |
| Webhook does not trigger a build | Jenkins URL is not reachable from GitHub, or events are missing | Check the webhook delivery log in GitHub and the Jenkins URL configuration |
| Stale test data after repeated runs | Old test volumes were reused | The pipeline uses `down -v`; for manual runs do the same |
| `docker compose down` fails during cleanup | Docker daemon or Compose is unavailable | Cleanup is best-effort; check the agent's Docker service |

---

## 9. Notes and limitations

- Kubernetes deployment is not implemented here. The deployment stage is a reserved placeholder for Student 5 and is disabled by default.
- GitHub Actions is intentionally not used.
- The pipeline relies on the existing `api/Dockerfile`, `worker/Dockerfile`, and `docker-compose.test.yml`. It does not change the application architecture.
- Test credentials are intentionally fixed and local. Do not reuse them outside the isolated test environment.
- The GHCR credential, repository credential, and webhook secret must be configured manually in Jenkins; they are never stored in the repository.
