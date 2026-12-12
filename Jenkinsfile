
pipeline {
    agent any

    stages {
        stage('Webhook Test') {
            steps {
                echo 'GitHub webhook successfully triggered Jenkins! V2'
                echo "Branch: ${env.BRANCH_NAME ?: 'Not detected'}"
                echo "Job: ${env.JOB_NAME}"
                echo "Build number: ${env.BUILD_NUMBER}"
            }
        }
    }
}
