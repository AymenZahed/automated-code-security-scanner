pipeline {
    agent any

    options {
        skipDefaultCheckout(true)
        timestamps()
        timeout(time: 45, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '20'))
        // The isolated test stack uses fixed host ports. Serialize every build
        // that may touch the stack, including dev, main, and the temporary
        // feature branch, across all Multibranch jobs.
        disableConcurrentBuilds()
        lock('scanner-test-stack')
    }

    parameters {
        string(
            name: 'GHCR_CREDENTIALS_ID',
            defaultValue: 'ghcr-credentials',
            description: 'Jenkins username/password credential for ghcr.io (main branch only).'
        )
        string(
            name: 'GHCR_OWNER',
            defaultValue: 'aymenzahed',
            description: 'Lowercase GitHub owner or organization used as the GHCR namespace.'
        )
        booleanParam(
            name: 'DEPLOY_ENABLED',
            defaultValue: false,
            description: 'Reserved for the Kubernetes deployment stage (Student 5). Keep disabled for now.'
        )
    }

    environment {
        VENV = '.venv'
        PYTHON = 'python3.12'
        API_IMAGE = 'security-scanner-api'
        WORKER_IMAGE = 'security-scanner-worker'

        // Isolated test services from docker-compose.test.yml.
        // These are local test-only credentials, never production secrets.
        POSTGRES_HOST = '127.0.0.1'
        POSTGRES_PORT = '5433'
        POSTGRES_USER = 'scanner_test'
        POSTGRES_PASSWORD = 'test-db-password'
        POSTGRES_DB = 'scanner_test'
        DATABASE_URL = 'postgresql://scanner_test:test-db-password@127.0.0.1:5433/scanner_test'
        REDIS_HOST = '127.0.0.1'
        REDIS_PORT = '6380'
        REDIS_PASSWORD = 'test-redis-password'
        REDIS_URL = 'redis://:test-redis-password@127.0.0.1:6380/0'
        MINIO_ENDPOINT = '127.0.0.1:9002'
        MINIO_ROOT_USER = 'minioadmin'
        MINIO_ROOT_PASSWORD = 'test-minio-password'
        MINIO_BUCKET = 'scanner-test'
        MINIO_SECURE = 'false'
    }

    stages {
        stage('Checkout') {
            steps {
                echo 'Checking out source code from GitHub...'
                checkout scm
                sh 'git log -1 --oneline'
            }
        }

        stage('Resolve Image Tag') {
            steps {
                script {
                    env.IMAGE_TAG = sh(
                        returnStdout: true,
                        script: 'git rev-parse HEAD'
                    ).trim()
                    echo "Docker image tag (Git commit SHA): ${env.IMAGE_TAG}"
                }
            }
        }

        stage('Install Dependencies') {
            when {
                anyOf {
                    branch 'dev'
                    branch 'main'
                    branch 'feat/Automated-Testing'
                }
            }
            steps {
                sh '''
                    set -eu
                    "$PYTHON" --version
                    rm -rf "$VENV"
                    "$PYTHON" -m venv "$VENV"
                    "$VENV/bin/python" -m pip install --upgrade pip
                    "$VENV/bin/pip" install -r requirements.txt
                '''
            }
        }

        stage('Start Isolated Test Services') {
            when {
                anyOf {
                    branch 'dev'
                    branch 'main'
                    branch 'feat/Automated-Testing'
                }
            }
            steps {
                sh '''
                    set -eu
                    docker compose -p scanner-test -f docker-compose.test.yml down -v --remove-orphans || true
                    # Wait only for long-running services. The one-shot MinIO
                    # initializer is run afterwards so its exit code is checked.
                    docker compose -p scanner-test -f docker-compose.test.yml up -d --wait postgres-test redis-test minio-test
                    docker compose -p scanner-test -f docker-compose.test.yml up minio-test-init
                    docker compose -p scanner-test -f docker-compose.test.yml ps
                '''
            }
        }

        stage('Automated Tests') {
            when {
                anyOf {
                    branch 'dev'
                    branch 'main'
                    branch 'feat/Automated-Testing'
                }
            }
            steps {
                sh '''
                    set -eu
                    rm -rf reports
                    mkdir -p reports
                    "$VENV/bin/pytest" tests/ -v --junitxml=reports/junit.xml
                '''
            }
            post {
                always {
                    junit allowEmptyResults: true, testResults: 'reports/junit.xml'
                    archiveArtifacts artifacts: 'reports/junit.xml', allowEmptyArchive: true
                }
            }
        }

        stage('Security Check (Bandit)') {
            when {
                branch 'main'
            }
            steps {
                sh '''
                    set -eu
                    mkdir -p reports
                    "$VENV/bin/bandit" -r app worker -ll -ii -f json -o reports/bandit.json
                '''
            }
            post {
                always {
                    archiveArtifacts artifacts: 'reports/bandit.json', allowEmptyArchive: true
                }
            }
        }

        stage('Build API Image') {
            when {
                anyOf {
                    branch 'dev'
                    branch 'main'
                    branch 'feat/Automated-Testing'
                }
            }
            steps {
                sh '''
                    set -eu
                    docker build -f api/Dockerfile \
                        --build-arg GIT_COMMIT="$IMAGE_TAG" \
                        --build-arg BUILD_DATE="$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
                        -t "$API_IMAGE:$IMAGE_TAG" .
                    docker image inspect "$API_IMAGE:$IMAGE_TAG" > /dev/null
                '''
            }
        }

        stage('Build Worker Image') {
            when {
                anyOf {
                    branch 'dev'
                    branch 'main'
                    branch 'feat/Automated-Testing'
                }
            }
            steps {
                sh '''
                    set -eu
                    docker build -f worker/Dockerfile \
                        --build-arg GIT_COMMIT="$IMAGE_TAG" \
                        --build-arg BUILD_DATE="$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
                        -t "$WORKER_IMAGE:$IMAGE_TAG" .
                    docker image inspect "$WORKER_IMAGE:$IMAGE_TAG" > /dev/null
                '''
            }
        }

        stage('Push Images to GHCR') {
            when {
                branch 'main'
            }
            steps {
                withEnv(["GHCR_OWNER=${params.GHCR_OWNER}"]) {
                    withCredentials([
                        usernamePassword(
                            credentialsId: params.GHCR_CREDENTIALS_ID,
                            usernameVariable: 'GHCR_USER',
                            passwordVariable: 'GHCR_TOKEN'
                        )
                    ]) {
                        sh '''
                            set -eu
                            API_REMOTE="ghcr.io/$GHCR_OWNER/$API_IMAGE"
                            WORKER_REMOTE="ghcr.io/$GHCR_OWNER/$WORKER_IMAGE"

                            echo "$GHCR_TOKEN" | docker login ghcr.io -u "$GHCR_USER" --password-stdin

                            # Immutable tag: full Git commit SHA (primary reference for releases).
                            docker tag "$API_IMAGE:$IMAGE_TAG" "$API_REMOTE:$IMAGE_TAG"
                            docker tag "$WORKER_IMAGE:$IMAGE_TAG" "$WORKER_REMOTE:$IMAGE_TAG"
                            docker push "$API_REMOTE:$IMAGE_TAG"
                            docker push "$WORKER_REMOTE:$IMAGE_TAG"

                            # Movable branch tag: consumed by the Kubernetes manifests so a
                            # deployment can pull a published image without editing YAML.
                            docker tag "$API_IMAGE:$IMAGE_TAG" "$API_REMOTE:$BRANCH_NAME"
                            docker tag "$WORKER_IMAGE:$IMAGE_TAG" "$WORKER_REMOTE:$BRANCH_NAME"
                            docker push "$API_REMOTE:$BRANCH_NAME"
                            docker push "$WORKER_REMOTE:$BRANCH_NAME"
                        '''
                    }
                }
            }
            post {
                always {
                    sh 'docker logout ghcr.io || true'
                }
            }
        }

        stage('Deploy (Kubernetes - reserved)') {
            when {
                allOf {
                    branch 'main'
                    expression { params.DEPLOY_ENABLED }
                }
            }
            steps {
                echo 'Kubernetes deployment is reserved for Student 5 and is not implemented in this pipeline yet.'
            }
        }
    }

    post {
        always {
            script {
                if (env.BRANCH_NAME in ['dev', 'main', 'feat/Automated-Testing']) {
                    sh 'docker compose -p scanner-test -f docker-compose.test.yml down -v --remove-orphans || true'
                }
            }
            archiveArtifacts artifacts: 'reports/**', allowEmptyArchive: true
        }
        success {
            echo 'Pipeline completed successfully.'
        }
        failure {
            echo 'Pipeline failed. Check the stage logs and archived reports.'
        }
    }
}
