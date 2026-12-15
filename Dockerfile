# ==================== Backend Dockerfile ====================
# Two stages: the compiler toolchain and pip's build artefacts stay in the builder, so the
# runtime image carries only the virtualenv and the system libraries the app loads.

# -------- Stage 1: build the virtualenv --------
FROM python:3.11-slim AS builder

RUN apt-get update && apt-get install -y --no-install-recommends gcc \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Copied before the source so code edits reuse the cached dependency layer.
COPY requirements.txt .
# B3: camelot's opencv-python-headless and img2table's opencv-contrib-python-headless both write
# cv2/; reinstalling contrib last makes its complete cv2.ximgproc win (see requirements.in).
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir --no-deps --force-reinstall opencv-contrib-python-headless==4.12.0.88 \
    && python -c "import cv2; assert hasattr(cv2.ximgproc, 'niBlackThreshold'), 'B3: non-contrib cv2 won'"

# -------- Stage 2: runtime --------
FROM python:3.11-slim

# tesseract + poppler are runtime dependencies of the OCR and PDF-to-image paths.
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-eng \
    poppler-utils \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /opt/venv /opt/venv

# LOG_FORMAT (Day 25): one JSON object per log line wherever the image runs (Render staging and
# production, compose), so lines can be filtered by request_id / trace_id. The venv keeps text.
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TESSERACT_PATH=/usr/bin/tesseract \
    LOG_FORMAT=json

# Unprivileged user: a compromised parser can't modify the code or the rest of the container.
RUN useradd --create-home --uid 1000 app

WORKDIR /app
COPY backend/app/ ./backend/app/
# T2 (Day 13): migrations run in the container before uvicorn (CMD below), and the app checks the
# head revision at startup, so the scripts ship in the image.
COPY alembic.ini ./
COPY alembic/ ./alembic/

# Only the runtime-state directories are writable by the app. They must exist and be owned by
# `app` in the image: an empty named volume copies this ownership the first time it is mounted.
# They sit beside the package, not inside it, because the app resolves them against its CWD.
RUN mkdir -p backend/data backend/uploads backend/logs \
    && chown -R app:app backend/data backend/uploads backend/logs

USER app
# The CWD is what puts `app` on sys.path for uvicorn, and where data/, uploads/, logs/ resolve.
WORKDIR /app/backend

EXPOSE 8000

# Slim images have no curl. urlopen raises on connection errors and non-2xx responses.
# start-period covers the ~10 s of library imports before uvicorn listens (no network calls at
# startup since Day 9).
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "import sys, urllib.request; urllib.request.urlopen(sys.argv[1], timeout=4)" "http://127.0.0.1:${PORT:-8000}/health" || exit 1

# sh -c expands Render's $PORT; exec replaces the shell so uvicorn is PID 1 and receives
# SIGTERM directly (graceful shutdown instead of a 10 s kill on `docker stop`).
# Migrations first, once per container start: a failed migration means the new version never
# starts (&&), instead of serving against a half-migrated schema. One Render instance, so no race.
# Day 22: `python -m app.db.upgrade` = `alembic upgrade head`, except that a schema newer than this
# image (a Render rollback) is left alone with a warning instead of failing the start.
# Day 21 (Decision 1A): this stays instead of a Render pre-deploy command, which free instances
# don't offer. Move the migration to a pre-deploy command when the service goes to a paid plan or
# more than one instance: N containers would run `alembic upgrade` concurrently (no lock).
CMD ["sh", "-c", "python -m app.db.upgrade && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
