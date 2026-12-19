# Multi-stage ML Training and Inference Worker Image
FROM python:3.11-slim AS builder

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

FROM python:3.11-slim AS runner

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    libgomp1 \
    curl \
    && rm -rf /var/lib/apt/lists/*

RUN addgroup --system appgroup && adduser --system --home /home/appuser --group appuser

COPY --from=builder /opt/venv /opt/venv
COPY --chown=appuser:appgroup backend /app/backend
COPY --chown=appuser:appgroup ml /app/ml
COPY --chown=appuser:appgroup data /app/data
COPY --chown=appuser:appgroup models /app/models
COPY --chown=appuser:appgroup scripts /app/scripts

ENV VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/app:/app/backend \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

USER appuser

RUN /opt/venv/bin/python /app/scripts/ml/prepare_training_data.py \
    && /opt/venv/bin/python /app/scripts/ml/train_models.py --module all

CMD ["python", "scripts/ml/evaluate_models.py"]
