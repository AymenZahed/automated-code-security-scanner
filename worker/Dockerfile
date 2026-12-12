# syntax=docker/dockerfile:1

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app

WORKDIR /app

# Create non-root user and working directories for uploads/reports
RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser \
    && mkdir -p /app/uploads /app/reports \
    && chown -R appuser:appgroup /app

# Install Python dependencies first for better layer caching
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy shared application modules and worker source code
COPY app/ ./app/
COPY worker/ ./worker/
RUN chown -R appuser:appgroup /app

USER appuser

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import pathlib; assert 'worker/main.py' in pathlib.Path('/proc/1/cmdline').read_text()" || exit 1

CMD ["python", "worker/main.py"]
