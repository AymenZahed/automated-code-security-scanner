pipeline {
    agent any

    options {
        skipDefaultCheckout(true)
    }

    stages {
        stage('Checkout') {
            steps {
                echo 'Checking out source code from GitHub...'
                checkout scm
            }
        }

        stage('Verify Source Code') {
            steps {
                echo 'Repository retrieved successfully!'
                sh 'pwd'
                sh 'ls -la'
                sh 'git log -1 --oneline'
            }
        }
    }

    post {
        success {
            echo 'Basic Jenkins pipeline completed successfully!'
        }
        failure {
            echo 'Pipeline failed. Check the console output.'
        }
    }
}