# syntax=docker/dockerfile:1
#
# Stages:
#   base         Python + pinned runtime dependencies only (requirements.txt)
#   development  base + test tools; code is bind-mounted (docker-compose.dev.yml)
#   runtime      immutable image: code + workflows + prebuilt search index (default)
#
# For reproducible production builds, pin the base image by digest:
#   FROM python:3.11-slim-bookworm@sha256:<digest>

FROM python:3.11-slim-bookworm AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore \
    PYTHONIOENCODING=utf-8

RUN apt-get update \
    && apt-get upgrade -y \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 1001 appuser \
    && useradd -m -u 1001 -g appuser -s /usr/sbin/nologin appuser

WORKDIR /app
COPY requirements.txt .
RUN python -m pip install -r requirements.txt

# --------------------------------------------------------------------------- development
FROM base AS development
COPY requirements-dev.txt .
RUN python -m pip install -r requirements-dev.txt
ENV ENVIRONMENT=development AUTO_INDEX=true
USER appuser
EXPOSE 8000
CMD ["python", "-m", "catalog", "serve", "--host", "0.0.0.0", "--port", "8000", "--reload"]

# --------------------------------------------------------------------------- runtime
FROM base AS runtime

# Only what the service needs: no tests, docs, ai-stack, medcards-ai, src/
COPY --chown=root:root catalog ./catalog
COPY --chown=root:root workflows ./workflows
COPY --chown=root:root context ./context
COPY --chown=root:root static ./static
COPY --chown=root:root api_server.py run.py workflow_db.py ./

# Build the index at image build time. Files stay owned by root and read-only
# for the app user: the running container never writes anything.
RUN python -m catalog index \
    && find /app -type d -exec chmod 755 {} + \
    && find /app -type f -exec chmod 644 {} +

ENV ENVIRONMENT=production \
    AUTO_INDEX=false \
    WORKFLOW_DB_PATH=/app/database/workflows.db \
    WEB_CONCURRENCY=2

USER appuser
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"

CMD ["python", "-m", "catalog", "serve", "--host", "0.0.0.0", "--port", "8000"]
