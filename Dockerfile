# syntax=docker/dockerfile:1
FROM node:22-bookworm-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
ENV NEXT_TELEMETRY_DISABLED=1
RUN npx next build

FROM python:3.13-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg tesseract-ocr tesseract-ocr-tur espeak-ng bubblewrap curl tini \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --uid 10001 --create-home hyb && mkdir /data && chown hyb /data
WORKDIR /app
COPY backend/requirements.lock ./
RUN pip install --no-cache-dir --no-deps -r requirements.lock
COPY backend/pyproject.toml backend/alembic.ini ./
COPY backend/migrations ./migrations
COPY backend/hyb ./hyb
COPY --from=web /web/out ./web
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HYB_ENV=production HYB_DATA_DIR=/data HYB_WEB_DIR=/app/web
USER hyb
VOLUME /data
EXPOSE 8000
ENTRYPOINT ["tini", "--"]
CMD ["sh", "-c", "python -m alembic upgrade head && exec python -m uvicorn hyb.main:app --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 20"]
