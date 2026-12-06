# Git Collaboration Workflow

## 1. Main Branches

- `main`: Stable and reviewed code.
- `dev`: Integration branch for team development.

## 2. Branch Naming Convention

Each student creates a separate branch for their task.

### Features

Format: `feature/short-description`

Examples:

- `feature/fastapi-setup`
- `feature/database-setup`
- `feature/docker-setup`
- `feature/github-jenkins-setup`
- `feature/kubernetes-setup`

### Bug Fixes

Format: `fix/short-description`

Example:

- `fix/api-health-endpoint`

### Documentation

Format: `docs/short-description`

Example:

- `docs/git-workflow`

## 3. Branch Rules

- Use lowercase letters.
- Separate words using hyphens.
- Do not use spaces.
- Create one branch per task.
- Create feature branches from `dev`.

## 4. Pull Request Rules

- Open Pull Requests targeting `dev`.
- Every Pull Request should be reviewed by at least one other student.
- Resolve review comments before merging.
- Do not push directly to `main`.
- Changes to `main` must go through a reviewed Pull Request.
