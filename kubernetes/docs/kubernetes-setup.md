# Kubernetes Deployment Guide

This document explains how to deploy the Automated Code Security Scanner on a Kubernetes cluster.

The application is deployed in the `scanner` namespace and uses Kubernetes Deployments, StatefulSets, Services, PersistentVolumeClaims, ConfigMaps, Secrets, and Jobs.

The deployment consists of:

- **FastAPI:** Exposes the application API.
- **Worker:** Processes scan jobs asynchronously.
- **PostgreSQL:** Stores scan information and security findings.
- **Redis:** Provides the scan-job queue.
- **MinIO:** Stores uploaded source-code archives.

Jenkins automates the application image update and deployment after successful CI/CD stages on the `main` branch.

---

## 1. Architecture Overview

The Kubernetes environment contains the following components:

| Component               | Kubernetes Resource   | Purpose                                       |
| ----------------------- | --------------------- | --------------------------------------------- |
| API                     | Deployment + Service  | Exposes the scanner API                       |
| Worker                  | Deployment            | Processes scan jobs                           |
| PostgreSQL              | Deployment + Service  | Stores application data                       |
| Redis                   | Deployment + Service  | Manages asynchronous jobs                     |
| MinIO                   | StatefulSet + Service | Stores uploaded archives                      |
| PostgreSQL storage      | PersistentVolumeClaim | Persists database data                        |
| Redis storage           | PersistentVolumeClaim | Persists Redis data                           |
| MinIO storage           | PersistentVolumeClaim | Persists uploaded files                       |
| Configuration           | ConfigMap             | Stores non-sensitive configuration            |
| Credentials             | Secret                | Stores database, Redis, and MinIO credentials |
| Database initialization | Job                   | Applies the database schema                   |
| MinIO initialization    | Job                   | Creates the required storage bucket           |

All application and infrastructure resources are deployed in the `scanner` namespace.

---

## 2. Prerequisites

Before deploying the application, prepare the following:

- A working Kubernetes cluster.
- `kubectl` installed and configured.
- Access to the cluster API.
- Docker images published to GitHub Container Registry.
- GHCR credentials if the container packages are private.
- A Kubernetes StorageClass that supports PersistentVolumeClaims.

Verify cluster connectivity:

```bash
kubectl cluster-info
kubectl get nodes
```

Check the available StorageClasses:

```bash
kubectl get storageclass
```

The PersistentVolumeClaims in this project request storage using the cluster's default StorageClass. Ensure a suitable default StorageClass exists.

---

## 3. Project Structure

The Kubernetes configuration files are organized as follows:

```text
kubernetes/
├── namespace.yaml
├── jenkins-rbac.yaml
│
├── config/
│   ├── configmap.yaml
│   └── secrets-example.yaml
│
├── database/
│   ├── postgres.yaml
│   ├── postgres-pvc.yaml
│   ├── postgres-init.yaml
│   ├── schema-configmap.yaml
│   ├── redis.yaml
│   └── redis-pvc.yaml
│
├── storage/
│   ├── minio.yaml
│   ├── minio-pvc.yaml
│   └── minio-init-job.yaml
│
├── application/
│   ├── api.yaml
│   ├── api-service.yaml
│   └── worker.yaml
│
└── docs/
    └── kubernetes-setup.md
```

Each directory groups resources according to their responsibility.

---

## 4. Create the Namespace

The namespace isolates the scanner application's resources from other workloads in the cluster.

Create it using:

```bash
kubectl apply -f kubernetes/namespace.yaml
```

Verify:

```bash
kubectl get namespaces
```

The namespace should appear as:

```text
scanner
```

All subsequent Kubernetes resources are created inside this namespace.

---

## 5. Configure Application Settings and Secrets

### 5.1 ConfigMap

The ConfigMap stores non-sensitive application configuration.

File:

```text
kubernetes/config/configmap.yaml
```

It defines settings such as:

| Variable              | Purpose                     |
| --------------------- | --------------------------- |
| `POSTGRES_HOST`       | PostgreSQL service hostname |
| `POSTGRES_PORT`       | PostgreSQL port             |
| `POSTGRES_DB`         | Database name               |
| `REDIS_HOST`          | Redis service hostname      |
| `REDIS_PORT`          | Redis port                  |
| `REDIS_DB`            | Redis database index        |
| `SCAN_QUEUE_NAME`     | Redis scan queue            |
| `SCAN_CONSUMER_GROUP` | Redis consumer group        |
| `MINIO_ENDPOINT`      | MinIO service endpoint      |
| `MINIO_BUCKET`        | Object-storage bucket       |
| `MINIO_SECURE`        | Whether MinIO uses HTTPS    |

Apply the ConfigMap:

```bash
kubectl apply -f kubernetes/config/configmap.yaml
```

### 5.2 Kubernetes Secret

Sensitive values are stored in a Kubernetes Secret.

The repository provides an example file:

```text
kubernetes/config/secrets-example.yaml
```

Create a local copy:

```bash
cp kubernetes/config/secrets-example.yaml \
   kubernetes/config/secrets.yaml
```

Edit `secrets.yaml` and replace the example values with your own credentials:

- PostgreSQL username and password.
- Redis password.
- MinIO root username and password.

Apply the Secret:

```bash
kubectl apply -f kubernetes/config/secrets.yaml
```

Verify that both resources exist:

```bash
kubectl get configmaps,secrets -n scanner
```

**Security:** Do not commit `secrets.yaml`, real credentials, or access tokens to Git. The example file contains placeholders and should not be used as production credentials.

---

## 6. Configure Persistent Storage

PersistentVolumeClaims provide storage that remains available across container restarts and pod recreation.

The project defines three claims:

| PVC            | Requested Storage | Purpose                       |
| -------------- | ----------------: | ----------------------------- |
| `postgres-pvc` |              1 Gi | PostgreSQL data               |
| `redis-pvc`    |              1 Gi | Redis data                    |
| `minio-pvc`    |              2 Gi | Uploaded source-code archives |

Apply the claims:

```bash
kubectl apply -f kubernetes/database/postgres-pvc.yaml
kubectl apply -f kubernetes/database/redis-pvc.yaml
kubectl apply -f kubernetes/storage/minio-pvc.yaml
```

Verify:

```bash
kubectl get pvc -n scanner
```

The claims should eventually reach the `Bound` status.

If a claim remains `Pending`, inspect the cluster's StorageClass and available persistent volumes:

```bash
kubectl describe pvc postgres-pvc -n scanner
kubectl get storageclass
kubectl get pv
```

---

## 7. Deploy Infrastructure Services

The infrastructure services must be available before deploying the application.

### 7.1 PostgreSQL

PostgreSQL stores scan records and security findings.

The deployment uses:

- A PostgreSQL container.
- A PersistentVolumeClaim for database storage.
- Credentials from `scanner-secrets`.
- Configuration from `scanner-configmap`.
- Readiness, liveness, and startup probes.
- A ClusterIP Service named `postgres`.

Apply:

```bash
kubectl apply -f kubernetes/database/postgres.yaml
```

Verify:

```bash
kubectl get deployment,service -n scanner
kubectl rollout status deployment/postgres -n scanner
```

### 7.2 Redis

Redis provides the queue used to process scan jobs asynchronously.

The deployment uses:

- Redis authentication.
- Persistent storage.
- Readiness and liveness probes.
- A ClusterIP Service named `redis`.

Apply:

```bash
kubectl apply -f kubernetes/database/redis.yaml
```

Verify:

```bash
kubectl rollout status deployment/redis -n scanner
```

### 7.3 MinIO

MinIO provides object storage for uploaded source-code archives.

It is deployed as a StatefulSet with persistent storage.

The MinIO service exposes:

| Port | Purpose       |
| ---- | ------------- |
| 9000 | MinIO API     |
| 9001 | MinIO Console |

Apply:

```bash
kubectl apply -f kubernetes/storage/minio.yaml
```

Verify:

```bash
kubectl get statefulset,service -n scanner
kubectl rollout status statefulset/minio -n scanner
```

---

## 8. Initialize Infrastructure

After PostgreSQL and MinIO are running, execute their initialization Jobs.

### 8.1 Initialize PostgreSQL Schema

The PostgreSQL initialization Job waits for the database to become ready and applies the SQL schema stored in the `postgres-schema` ConfigMap.

First, create the schema ConfigMap:

```bash
kubectl apply -f kubernetes/database/schema-configmap.yaml
```

Then wait for PostgreSQL:

```bash
kubectl rollout status deployment/postgres -n scanner
```

Create the initialization Job:

```bash
kubectl apply -f kubernetes/database/postgres-init.yaml
```

Verify:

```bash
kubectl get jobs -n scanner
kubectl logs job/postgres-init -n scanner
```

The Job should complete successfully.

### 8.2 Initialize MinIO Bucket

The MinIO initialization Job waits for MinIO, authenticates using the configured Secret, and creates the configured bucket if it does not already exist.

Apply:

```bash
kubectl apply -f kubernetes/storage/minio-init-job.yaml
```

Verify:

```bash
kubectl get jobs -n scanner
kubectl logs job/minio-init -n scanner
```

The initialization Job should complete successfully.

---

## 9. Configure GHCR Image Pull Access

The API and Worker manifests reference the `ghcr-secret` image pull Secret.

If the GHCR packages are private, Kubernetes needs credentials to download the images.

Create the Secret in the `scanner` namespace:

```bash
read -s GHCR_TOKEN

kubectl create secret docker-registry ghcr-secret \
    --namespace scanner \
    --docker-server=ghcr.io \
    --docker-username=<github-username> \
    --docker-password="$GHCR_TOKEN"

unset GHCR_TOKEN
```

Replace `<github-username>` with the GitHub account that has access to the packages.

The token needs `read:packages` permission.

Verify:

```bash
kubectl get secret ghcr-secret -n scanner
```

If the Secret already exists, update it using an appropriate secure credential-management process rather than creating a duplicate.

If the packages are public, the image pull Secret may not be necessary, but the manifests currently reference it. Keep the Secret or deliberately update the manifests to remove that reference.

---

## 10. Deploy the Application

The application consists of two custom Docker images:

- `security-scanner-api`
- `security-scanner-worker`

Both images are published to GHCR by Jenkins after the required checks succeed on `main`.

### 10.1 Configure Image Versions

The application manifests contain image references with a commit-SHA tag.

Files:

```text
kubernetes/application/api.yaml
kubernetes/application/worker.yaml
```

Before a first manual deployment, ensure both image references point to an existing published commit-SHA tag.

Example:

```text
ghcr.io/aymenzahed/security-scanner-api:<commit-sha>
ghcr.io/aymenzahed/security-scanner-worker:<commit-sha>
```

Replace `<commit-sha>` with the actual published image tag. Do not assume that an older tag in a manifest is still available.

### 10.2 Deploy the API

Apply the API Deployment:

```bash
kubectl apply -f kubernetes/application/api.yaml
```

The API container listens on port `8000` and uses the ConfigMap and Secret for its environment variables.

The deployment also defines HTTP readiness and liveness probes using `/health`.

### 10.3 Create the API Service

Apply:

```bash
kubectl apply -f kubernetes/application/api-service.yaml
```

The `scanner-api` ClusterIP Service exposes port `8000` inside the cluster.

### 10.4 Deploy the Worker

Apply:

```bash
kubectl apply -f kubernetes/application/worker.yaml
```

The Worker consumes scan jobs from Redis, processes uploaded archives, runs Bandit, and stores the resulting findings.

### 10.5 Verify Application Deployments

```bash
kubectl get deployments -n scanner
kubectl get pods -n scanner
kubectl get services -n scanner
```

Wait for the application rollouts:

```bash
kubectl rollout status deployment/scanner-api -n scanner
kubectl rollout status deployment/scanner-worker -n scanner
```

---

## 11. Configure Jenkins Kubernetes Deployment

Jenkins updates the API and Worker deployments automatically after the main-branch pipeline successfully publishes the Docker images.

### 11.1 Create a ServiceAccount

Create a ServiceAccount for Jenkins inside the `scanner` namespace:

```bash
kubectl create serviceaccount jenkins-deployer -n scanner
```

If it already exists, do not create another one.

### 11.2 Configure RBAC

The repository provides:

```text
kubernetes/jenkins-rbac.yaml
```

It defines a Role and RoleBinding for the `jenkins-deployer` ServiceAccount.

The permissions allow Jenkins to:

- Read deployments.
- List and watch deployments.
- Patch deployments to update container images.
- Read and inspect pods.

Apply:

```bash
kubectl apply -f kubernetes/jenkins-rbac.yaml
```

Verify the permissions:

```bash
kubectl auth can-i get deployments \
    --as=system:serviceaccount:scanner:jenkins-deployer \
    -n scanner

kubectl auth can-i patch deployments \
    --as=system:serviceaccount:scanner:jenkins-deployer \
    -n scanner

kubectl auth can-i get pods \
    --as=system:serviceaccount:scanner:jenkins-deployer \
    -n scanner
```

The commands should return `yes` for the permissions granted by the Role.

### 11.3 Configure Jenkins Credentials

Create a Jenkins credential:

| Setting | Value                                                     |
| ------- | --------------------------------------------------------- |
| Kind    | Secret file                                               |
| ID      | `kubernetes-config`                                       |
| File    | Kubeconfig configured for the `jenkins-deployer` identity |

The kubeconfig must point to the Kubernetes API endpoint reachable from the Jenkins agent.

For remote clusters, ensure that the Jenkins agent has network access to the API server and trusts its certificate.

Do not commit kubeconfig files or ServiceAccount tokens to the repository.

### 11.4 Jenkins Deployment Process

On the `main` branch, Jenkins performs the following actions:

1. Runs automated tests.
2. Runs Bandit security analysis.
3. Builds the API and Worker images.
4. Pushes both images to GHCR using the commit SHA.
5. Loads the `kubernetes-config` credential.
6. Updates the API Deployment image.
7. Updates the Worker Deployment image.
8. Waits for both Kubernetes rollouts to complete.

The deployment stage is controlled by the `DEPLOY_ENABLED` parameter in the Jenkinsfile.

If the parameter is disabled, Jenkins skips Kubernetes deployment.

---

## 12. Verify the Complete Deployment

After deploying the application, inspect the cluster.

### 12.1 Check All Resources

```bash
kubectl get all -n scanner
kubectl get pvc -n scanner
kubectl get jobs -n scanner
```

### 12.2 Check Pod Status

```bash
kubectl get pods -n scanner -o wide
```

Infrastructure and application pods should reach the `Running` status. Initialization Jobs should reach `Completed`.

### 12.3 Check Container Images

```bash
kubectl get deployments -n scanner \
    -o jsonpath='{range .items[*]}{.metadata.name}{" -> "}{.spec.template.spec.containers[0].image}{"\n"}{end}'
```

Verify that the API and Worker use the expected GHCR commit-SHA tags.

### 12.4 Inspect Logs

API:

```bash
kubectl logs deployment/scanner-api -n scanner --tail=100
```

Worker:

```bash
kubectl logs deployment/scanner-worker -n scanner --tail=100
```

PostgreSQL:

```bash
kubectl logs deployment/postgres -n scanner --tail=100
```

Redis:

```bash
kubectl logs deployment/redis -n scanner --tail=100
```

MinIO:

```bash
kubectl logs statefulset/minio -n scanner --tail=100
```

### 12.5 Access the API Locally

The API Service is a ClusterIP service, so it is not directly exposed outside the cluster.

Use port forwarding:

```bash
kubectl port-forward -n scanner \
    svc/scanner-api 8000:8000
```

Then open:

```text
http://localhost:8000/docs
```

The Swagger interface allows you to inspect and test the available API endpoints.

Check the health endpoint:

```bash
curl http://localhost:8000/health
```

### 12.6 Test a Real Scan

After confirming that the API is available:

1. Open the Swagger interface.
2. Inspect the scan-upload endpoint.
3. Upload a valid ZIP archive containing source code.
4. Retrieve the scan status using the API.
5. Verify that the Worker processes the scan.
6. Inspect the findings returned by the API.

Check the Worker logs during processing:

```bash
kubectl logs deployment/scanner-worker -n scanner -f
```

A successful deployment rollout alone does not prove that the complete scanning workflow works. A real scan should also be tested.

---

## 13. Update and Roll Back Deployments

### 13.1 Update Application Images Manually

To update the API image:

```bash
kubectl set image deployment/scanner-api \
    api=ghcr.io/aymenzahed/security-scanner-api:<commit-sha> \
    -n scanner
```

To update the Worker image:

```bash
kubectl set image deployment/scanner-worker \
    worker=ghcr.io/aymenzahed/security-scanner-worker:<commit-sha> \
    -n scanner
```

Replace `<commit-sha>` with an existing published version.

### 13.2 Check Rollout History

```bash
kubectl rollout history deployment/scanner-api -n scanner
kubectl rollout history deployment/scanner-worker -n scanner
```

### 13.3 Roll Back a Deployment

If a new application image causes deployment problems, a previous revision can be restored:

```bash
kubectl rollout undo deployment/scanner-api -n scanner
kubectl rollout undo deployment/scanner-worker -n scanner
```

Verify the rollback:

```bash
kubectl rollout status deployment/scanner-api -n scanner
kubectl rollout status deployment/scanner-worker -n scanner
```

A rollback restores the previous Deployment revision. It does not reverse database schema or data changes, so database compatibility must be considered separately.

---

## 14. Troubleshooting

| Problem                              | Possible Cause                                                 | Recommended Action                                     |
| ------------------------------------ | -------------------------------------------------------------- | ------------------------------------------------------ |
| PVC remains `Pending`                | No suitable StorageClass or provisioner                        | Inspect StorageClasses and PVC events                  |
| Pod is `Pending`                     | Insufficient cluster resources or storage issue                | Inspect pod events                                     |
| `ImagePullBackOff`                   | Incorrect image tag or missing GHCR credentials                | Verify the image tag and `ghcr-secret`                 |
| `CrashLoopBackOff`                   | Application configuration or startup error                     | Inspect container logs                                 |
| API readiness probe fails            | API is not healthy or health route is unavailable              | Inspect API logs and `/health`                         |
| PostgreSQL is unavailable            | Database credentials or storage problem                        | Inspect PostgreSQL logs and Secret values              |
| Redis authentication fails           | Incorrect Redis password                                       | Compare Secret configuration with application settings |
| MinIO initialization fails           | MinIO is not ready or credentials are incorrect                | Inspect MinIO and initialization Job logs              |
| Database initialization fails        | PostgreSQL is unavailable or schema configuration is incorrect | Inspect `postgres-init` Job logs                       |
| API cannot reach services            | Incorrect service names or configuration                       | Verify ConfigMap values and Services                   |
| Jenkins cannot connect to Kubernetes | Invalid kubeconfig or network access problem                   | Verify `kubernetes-config` and API connectivity        |
| Jenkins deployment fails             | Insufficient RBAC permissions or unhealthy rollout             | Check ServiceAccount permissions and pod events        |

Useful diagnostic commands:

```bash
kubectl describe pod <pod-name> -n scanner
kubectl get events -n scanner --sort-by=.metadata.creationTimestamp
kubectl describe deployment scanner-api -n scanner
kubectl describe deployment scanner-worker -n scanner
```

---

## 15. Cleanup

To remove the application resources:

```bash
kubectl delete -f kubernetes/application/
```

To remove the infrastructure resources:

```bash
kubectl delete -f kubernetes/storage/
kubectl delete -f kubernetes/database/
```

Remove configuration resources:

```bash
kubectl delete -f kubernetes/config/configmap.yaml
kubectl delete -f kubernetes/config/secrets.yaml
kubectl delete -f kubernetes/database/schema-configmap.yaml
```

Remove the namespace:

```bash
kubectl delete -f kubernetes/namespace.yaml
```

**Warning:** Deleting the namespace removes its resources, including Secrets and PersistentVolumeClaims. Depending on the StorageClass reclaim policy, persistent volume data may also be deleted. Do not run cleanup commands on an environment whose data must be preserved.

---

## 16. Summary

The Kubernetes deployment provides an environment for running the Automated Code Security Scanner using separate application and infrastructure components.

PostgreSQL, Redis, and MinIO provide the required backend services. The API receives scan requests, while the Worker processes scan jobs asynchronously.

PersistentVolumeClaims provide storage, ConfigMaps and Secrets provide configuration, and initialization Jobs prepare the database and object-storage bucket.

Jenkins integrates with Kubernetes through a restricted ServiceAccount and RBAC permissions. After successful testing, security analysis, and GHCR publishing on `main`, Jenkins updates the API and Worker deployments using their commit-SHA image tags.

This provides an automated and repeatable deployment workflow.
