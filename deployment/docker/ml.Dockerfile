# ML Training and Inference Worker Image
FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    libpq-dev \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY backend /app/backend
COPY ml /app/ml
COPY data /app/data
COPY models /app/models
COPY scripts /app/scripts

ENV PYTHONPATH=/app:/app/backend \
    PYTHONUNBUFFERED=1

CMD ["python", "scripts/ml/evaluate_models.py"]
