# ---- Stage 1: Build ----
FROM python:3.12-slim AS builder

# Dependency isolation.
RUN python -m venv /opt/venv

ENV PATH=/opt/venv/bin:$PATH \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

# Install runtime-only dependencies.
COPY requirements.txt ./
COPY scripts/dependencies.py scripts/dependencies.py

RUN python scripts/dependencies.py install runtime \
    && python -c "import ev2gym.models.ev, ev2gym.models.ev_charger"


# ---- Stage 2: Production ----
FROM python:3.12-slim

ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv

# Security: run as non-root user.
RUN useradd -m appuser

# Copy only runtime-required application files (explicit allowlist; .git, local venvs,
# tests, research outputs, and generated benchmark artifacts are excluded).
COPY alembic.ini ./
COPY migrations ./migrations
COPY config ./config
COPY prompts ./prompts
COPY src ./src
COPY eval/evidence/2026-11-24-unified-core-frozen-baseline/manifest.json \
     eval/evidence/2026-11-24-unified-core-frozen-baseline/benchmark.json \
     ./eval/evidence/2026-11-24-unified-core-frozen-baseline/

# The source commit is build metadata (unknown is explicit for ad-hoc builds).
# The content hash is computed from the actual packaged src/config, not the host Git tree.
ARG CP_SOURCE_COMMIT=unknown
ARG CP_SOURCE_DIRTY_FINGERPRINT=""
RUN python -m src.services.build_provenance --root /app --commit "$CP_SOURCE_COMMIT" --dirty "$CP_SOURCE_DIRTY_FINGERPRINT"

RUN mkdir -p /app/data \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --retries=3 \
    CMD python -c "import os, urllib.request as u; u.urlopen('http://localhost:%s/health' % os.environ.get('PORT', '8000'))" || exit 1

# Provision the PostgreSQL schema, catalogs and accounts before startup.
# The checkpoint serves loopback only. Public hosting requires a separate decision.
# Keep one worker because station runtime, WebSocket connections,
# event bus and chat checkpoints are process-local.
CMD ["sh", "-c", "exec uvicorn src.main:app --host 127.0.0.1 --port ${PORT:-8000} --workers 1 --no-proxy-headers"]
