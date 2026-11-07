# Hourwisely: one image for the web app and the one-off migrate step.
#   docker build -t hourwisely .                                  (this machine's architecture)
#   docker buildx build --platform linux/amd64,linux/arm64 .     (both: Azure's ARM VM and x86 hosts)
# Settings come from the environment (docker compose: deploy/compose.env); no .env file is ever copied in.

# ---- 1. The UI: built once, on the builder's own architecture (the output is plain files) ----
FROM --platform=$BUILDPLATFORM node:24.16.0-bookworm-slim AS ui
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- 2. The app ----
FROM python:3.11.14-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    SERVE_FRONTEND=true
WORKDIR /app/backend

COPY backend/requirements.txt ./
RUN pip install -r requirements.txt

# Code only: no tests, no local data, no .env (see .dockerignore).
COPY backend/app ./app
COPY backend/alembic ./alembic
COPY backend/alembic.ini ./
COPY backend/scripts ./scripts
COPY --from=ui /src/frontend/dist /app/frontend/dist

# Never root. Uploads and the receipt-review checkpoints live in /app/backend/data (a volume).
RUN useradd --system --uid 10001 --home-dir /app --shell /usr/sbin/nologin hourwisely \
    && mkdir -p /app/backend/data/uploads \
    && chown -R hourwisely:hourwisely /app/backend/data
USER hourwisely

EXPOSE 8000
# No curl in a slim image: ask /healthz with Python itself.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4).status == 200 else 1)"]

# One process: the web app plus its background threads (receipt reader, mail sender). One instance
# only until the worker split (4C). uvicorn trusts X-Forwarded-* only from 127.0.0.1 (its default);
# the visitor IP behind the tunnel comes from CF-Connecting-IP (TRUSTED_PROXY_NETWORKS), not from here.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
