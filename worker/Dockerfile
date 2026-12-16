# syntax=docker/dockerfile:1

# Base image is pinned to an exact Python patch release and Debian release so
# that `docker build` is reproducible across developer machines and CI.
# Rebuild with `--pull` when a new Python 3.11 patch release must be picked up.
FROM python:3.11.18-slim-bookworm

# Build metadata injected by CI (Jenkins "Resolve Image Tag" stage):
#   docker build --build-arg GIT_COMMIT=<git-sha> --build-arg BUILD_DATE=<iso8601> ...
ARG GIT_COMMIT=unknown
ARG BUILD_DATE=unknown

LABEL org.opencontainers.image.title="security-scanner-worker" \
      org.opencontainers.image.description="Bandit scanning worker of the Automated Code Security Scanner" \
      org.opencontainers.image.source="https://github.com/AymenZahed/automated-code-security-scanner" \
      org.opencontainers.image.revision="${GIT_COMMIT}" \
      org.opencontainers.image.created="${BUILD_DATE}"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app

WORKDIR /app

# Create the non-root runtime user and the writable data directories.
# /app/uploads and /app/reports are backed by named volumes in docker-compose.yml.
RUN addgroup --system appgroup \
    && adduser --system --ingroup appgroup appuser \
    && mkdir -p /app/uploads /app/reports \
    && chown -R appuser:appgroup /app

# Dependencies are installed first (better layer caching) and byte-compilation is
# skipped: PYTHONDONTWRITEBYTECODE=1 already prevents .pyc files from being written
# at runtime, so compiling them during the build only inflates the image.
COPY requirements.txt .
RUN pip install --no-cache-dir --no-compile -r requirements.txt

# Copy only the shared application modules and the worker source code (see
# .dockerignore) and hand ownership directly to the runtime user instead of
# adding a separate chown layer.
COPY --chown=appuser:appgroup app/ ./app/
COPY --chown=appuser:appgroup worker/ ./worker/

USER appuser

# The worker has no listening port; the health check asserts that PID 1 is still
# the worker process, so a crashed loop is reported as unhealthy.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import pathlib; assert 'worker/main.py' in pathlib.Path('/proc/1/cmdline').read_text()" || exit 1

# Required environment (validated at startup, see docker-compose.yml):
#   DATABASE_URL, REDIS_URL, MINIO_ENDPOINT (+ credentials), MINIO_BUCKET
CMD ["python", "worker/main.py"]
