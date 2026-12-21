# Multi-stage build for FastAPI Backend
FROM python:3.11-slim AS builder

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY backend/requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# Final runtime image
FROM python:3.11-slim AS runner

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    libgomp1 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user
RUN addgroup --system appgroup && adduser --system --home /home/appuser --group appuser

COPY --from=builder /opt/venv /opt/venv
COPY --chown=appuser:appgroup backend /app/backend
COPY --chown=appuser:appgroup ml /app/ml
COPY --chown=appuser:appgroup data /app/data
COPY --chown=appuser:appgroup models /app/models
COPY --chown=appuser:appgroup scripts /app/scripts
COPY --chown=appuser:appgroup deployment/docker/backend-entrypoint.sh /app/backend-entrypoint.sh

RUN sed -i 's/\r$//' /app/backend-entrypoint.sh && chmod +x /app/backend-entrypoint.sh

ENV VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/app:/app/backend \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8000

WORKDIR /app/backend

USER appuser

# Train and strictly validate baseline ML artifacts inside the image so failed validation blocks release
RUN cd /app \
    && /opt/venv/bin/python /app/scripts/ml/prepare_training_data.py \
    && /opt/venv/bin/python /app/scripts/ml/train_models.py --module all \
    && /opt/venv/bin/python /app/scripts/ml/evaluate_models.py --output /app/models/artifacts/evaluation_summary.json --strict

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:${PORT:-8000}/health || exit 1

ENTRYPOINT ["/app/backend-entrypoint.sh"]
