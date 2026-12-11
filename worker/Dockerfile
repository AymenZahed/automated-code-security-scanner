# syntax=docker/dockerfile:1

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
ENV PYTHONPATH=/app

# Create non-root user and working directories for uploads/reports
RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser \
    && mkdir -p /app/uploads /app/reports \
    && chown -R appuser:appgroup /app

# Install Python dependencies (e.g., bandit, redis, database & storage clients)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application and worker source code
COPY app/ ./app/
COPY worker/ ./worker/

RUN chown -R appuser:appgroup /app

USER appuser

# Expects worker entrypoint at main.py (adjust module/command if entrypoint differs)
CMD ["python", "worker/main.py"]
