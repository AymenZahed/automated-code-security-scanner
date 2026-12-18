
pipeline {
    agent any

    options {
        skipDefaultCheckout(true)
        timestamps()
        timeout(time: 45, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '20'))
        disableConcurrentBuilds()
        lock('scanner-test-stack')
    }

    parameters {
        string(
            name: 'GHCR_CREDENTIALS_ID',
            defaultValue: 'ghcr-credentials',
            description: 'Jenkins GHCR credentials ID'
        )

        string(
            name: 'GHCR_OWNER',
            defaultValue: 'aymenzahed',
            description: 'GitHub username or organization'
        )

        booleanParam(
            name: 'DEPLOY_ENABLED',
            defaultValue: true,
            description: 'Enable Kubernetes deployment on main only'
        )
    }

    environment {
        VENV = '.venv'
        PYTHON = 'python3.12'

        API_IMAGE = 'security-scanner-api'
        WORKER_IMAGE = 'security-scanner-worker'
        

        TEST_COMPOSE = 'docker-compose.test.yml'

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
                echo 'Checking out source code...'
                checkout scm
                sh 'git log -1 --oneline'
            }
        }

        stage('Resolve Image Tag') {
            steps {
                script {
                    env.IMAGE_TAG = sh(
                        script: 'git rev-parse HEAD',
                        returnStdout: true
                    ).trim()
                }

                echo "Docker image tag: ${IMAGE_TAG}"
            }
        }

        stage('Install Dependencies') {
            steps {
                sh '''
                    ${PYTHON} -m venv ${VENV}

                    . ${VENV}/bin/activate

                    python -m pip install --upgrade pip
                    pip install -r requirements.txt
                '''
            }
        }

        stage('Start Isolated Test Services') {
            steps {
                sh '''
                    docker compose -f ${TEST_COMPOSE} up -d --wait \
                        postgres-test redis-test minio-test

                    docker compose -f ${TEST_COMPOSE} run --rm minio-test-init
                '''
            }
        }

        stage('Automated Tests') {
            steps {
                sh '''
                    . ${VENV}/bin/activate

                    mkdir -p reports

                    pytest tests/ -v \
                        --junitxml=reports/junit.xml
                '''
            }
        }

        stage('Build API Image') {
            steps {
                sh '''
                    docker build \
                        -f api/Dockerfile \
                        -t ${API_IMAGE}:${IMAGE_TAG} .
                '''
            }
        }

        stage('Build Worker Image') {
            steps {
                sh '''
                    docker build \
                        -f worker/Dockerfile \
                        -t ${WORKER_IMAGE}:${IMAGE_TAG} .
                '''
            }
        }

        stage('Security Check (Bandit)') {
            when {
                anyOf{
                    branch 'main'
                    branch 'feat/jenkins-kubernetes-integration'
                } 
            }

            steps {
                sh '''
                    . ${VENV}/bin/activate

                    mkdir -p reports

                    bandit -r app worker -ll -ii \
                        -f json \
                        -o reports/bandit.json
                '''
            }
        }

        stage('Push Images to GHCR') {
            when {
                anyOf {
                    branch 'main'
                    branch 'feat/jenkins-kubernetes-integration'
                }
            }

            steps {
                withCredentials([
                    usernamePassword(
                        credentialsId: params.GHCR_CREDENTIALS_ID,
                        usernameVariable: 'GHCR_USER',
                        passwordVariable: 'GHCR_TOKEN'
                    )
                ]) {
                    sh '''
                        echo "$GHCR_TOKEN" | docker login ghcr.io \
                            -u "$GHCR_USER" \
                            --password-stdin

                        docker tag ${API_IMAGE}:${IMAGE_TAG} \
                            ghcr.io/${GHCR_OWNER}/${API_IMAGE}:${IMAGE_TAG}

                        docker tag ${WORKER_IMAGE}:${IMAGE_TAG} \
                            ghcr.io/${GHCR_OWNER}/${WORKER_IMAGE}:${IMAGE_TAG}

                        docker push \
                            ghcr.io/${GHCR_OWNER}/${API_IMAGE}:${IMAGE_TAG}

                        docker push \
                            ghcr.io/${GHCR_OWNER}/${WORKER_IMAGE}:${IMAGE_TAG}

                        docker logout ghcr.io
                    '''
                }
            }
        }

        stage('Deploy to Kubernetes') {
            when {
                allOf {
                    anyOf{
                        branch 'main'
                        branch 'feat/jenkins-kubernetes-integration'
                    }
                    expression { params.DEPLOY_ENABLED }
                }
            }

            steps {
                withCredentials([
                    file(
                        credentialsId: 'kubernetes-config',
                        variable: 'KUBECONFIG'
                    )
                ]) {
                    sh '''
                        echo "Checking Kubernetes connection..."

                        kubectl get deployments -n scanner

                        echo "Updating API image..."

                        kubectl set image deployment/scanner-api \
                            api=ghcr.io/${GHCR_OWNER}/${API_IMAGE}:${IMAGE_TAG} \
                            -n scanner

                        echo "Updating Worker image..."

                        kubectl set image deployment/scanner-worker \
                            worker=ghcr.io/${GHCR_OWNER}/${WORKER_IMAGE}:${IMAGE_TAG} \
                            -n scanner

                        echo "Waiting for API rollout..."

                        kubectl rollout status deployment/scanner-api \
                            -n scanner --timeout=180s

                        echo "Waiting for Worker rollout..."

                        kubectl rollout status deployment/scanner-worker \
                            -n scanner --timeout=180s
                    '''
                }
            }
        }
    }

    post {
        always {
            script {
                echo 'Cleaning isolated test services...'

                sh '''
                    docker compose -f ${TEST_COMPOSE} \
                        down -v --remove-orphans || true
                '''
            }

            junit(
                testResults: 'reports/junit.xml',
                allowEmptyResults: true
            )

            archiveArtifacts(
                artifacts: 'reports/**',
                allowEmptyArchive: true
            )
        }

        success {
            echo "Pipeline completed successfully for ${BRANCH_NAME}"
        }

        failure {
            echo "Pipeline failed for ${BRANCH_NAME}"
        }
    }
}
