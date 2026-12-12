pipeline {
    agent any

    options {
        skipDefaultCheckout(true)
        timestamps()
        timeout(time: 45, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '20'))
    }

    parameters {
        booleanParam(
            name: 'PUSH_IMAGES',
            defaultValue: false,
            description: 'Push API and worker images to GHCR after tests, Bandit, and image builds succeed.'
        )
        string(
            name: 'GHCR_CREDENTIALS_ID',
            defaultValue: 'ghcr-credentials',
            description: 'Jenkins username/password credential used to authenticate to ghcr.io.'
        )
        string(
            name: 'GHCR_OWNER',
            defaultValue: 'aymenzahed',
            description: 'Lowercase GitHub owner or organization used as the GHCR image namespace.'
        )
    }

    environment {
        VENV = '.venv'
        PYTHON = 'python3.11'
        IMAGE_TAG = "build-${BUILD_NUMBER}"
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

        stage('Install Dependencies') {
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

        stage('Start Test Services') {
            steps {
                sh '''
                    set -eu
                    docker compose -p scanner-test -f docker-compose.test.yml down -v --remove-orphans || true
                    docker compose -p scanner-test -f docker-compose.test.yml up -d --wait
                    docker compose -p scanner-test -f docker-compose.test.yml ps
                '''
            }
        }

        stage('Automated Tests') {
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

        stage('Build Docker Images') {
            steps {
                sh '''
                    set -eu
                    docker build -f api/Dockerfile -t "$API_IMAGE:$IMAGE_TAG" .
                    docker build -f worker/Dockerfile -t "$WORKER_IMAGE:$IMAGE_TAG" .
                    docker image inspect "$API_IMAGE:$IMAGE_TAG" > /dev/null
                    docker image inspect "$WORKER_IMAGE:$IMAGE_TAG" > /dev/null
                '''
            }
        }

        stage('Push Images to GHCR') {
            when {
                allOf {
                    expression { params.PUSH_IMAGES }
                    anyOf {
                        branch 'dev'
                        branch 'main'
                    }
                }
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

                            docker tag "$API_IMAGE:$IMAGE_TAG" "$API_REMOTE:$IMAGE_TAG"
                            docker tag "$WORKER_IMAGE:$IMAGE_TAG" "$WORKER_REMOTE:$IMAGE_TAG"
                            docker push "$API_REMOTE:$IMAGE_TAG"
                            docker push "$WORKER_REMOTE:$IMAGE_TAG"

                            docker tag "$API_IMAGE:$IMAGE_TAG" "$API_REMOTE:latest"
                            docker tag "$WORKER_IMAGE:$IMAGE_TAG" "$WORKER_REMOTE:latest"
                            docker push "$API_REMOTE:latest"
                            docker push "$WORKER_REMOTE:latest"
                        '''
                    }
                }
            }
        }

        // Stage 8 (Kubernetes deployment) is intentionally left for the later
        // orchestration phase, once the manifests are available.
    }

    post {
        always {
            sh 'docker compose -p scanner-test -f docker-compose.test.yml down -v --remove-orphans || true'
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
