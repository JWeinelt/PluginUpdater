
pipeline {
    agent none

    options {
        timestamps()
        disableConcurrentBuilds()
        buildDiscarder(logRotator(numToKeepStr: '10'))
    }

    environment {
        APP_NAME = 'PluginManager'
    }

    stages {
        stage('Build') {
            parallel {
                stage('Windows') {
                    agent {
                        label 'windows'
                    }

                    steps {
                        bat '''
                            uv --version
                            uv sync --frozen
                        '''

                        bat '''
                            uv run pyinstaller ^
                                --onefile ^
                                --clean ^
                                --name %APP_NAME% ^
                                main.py
                        '''

                        archiveArtifacts artifacts: 'dist/*.exe',
                                         fingerprint: true
                    }
                }

                stage('Linux') {
                    agent {
                        label 'linux-debian'
                    }

                    steps {
                        sh '''
                            uv --version
                            uv sync --frozen
                        '''

                        sh '''
                            uv run pyinstaller \
                                --onefile \
                                --clean \
                                --name "$APP_NAME" \
                                main.py
                        '''

                        sh '''
                            chmod +x dist/$APP_NAME
                        '''

                        archiveArtifacts artifacts: 'dist/*',
                                         fingerprint: true
                    }
                }
            }
        }
    }

    post {
        success {
            echo 'Building finished!'
        }

        failure {
            echo 'One or more builds failed!'
        }

        always {
            echo 'Build finished.'
        }
    }
}
