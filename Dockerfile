FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY frontend ./frontend
COPY tests ./tests

RUN mkdir -p /app/uploads /data \
    && useradd --create-home --uid 10001 aquapulse \
    && chown -R aquapulse:aquapulse /app /data
USER aquapulse

ENV DATABASE_URL=sqlite:////data/aquapulse.db \
    UPLOAD_DIR=/data/uploads \
    PORT=8000

EXPOSE 8000

HEALTHCHECK --interval=45s --timeout=8s --start-period=25s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${PORT}/api/health" >/dev/null || exit 1

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
