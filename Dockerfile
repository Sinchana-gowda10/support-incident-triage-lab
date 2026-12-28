# syntax=docker/dockerfile:1
# MobilityTrack API (fictional) - multi-stage image. Built and run only in GitHub Actions.

# ---- build stage: resolve and install the runtime dependencies into a venv ----
FROM python:3.12-slim AS build
WORKDIR /build
COPY requirements-runtime.txt .
RUN python -m venv /opt/venv \
 && /opt/venv/bin/python -m pip install --no-cache-dir --upgrade pip \
 && /opt/venv/bin/python -m pip install --no-cache-dir -r requirements-runtime.txt

# ---- runtime stage: slim base, venv copied in, non-root user ----
FROM python:3.12-slim AS runtime
LABEL org.opencontainers.image.source="https://github.com/Sinchana-gowda10/support-incident-triage-lab" \
      org.opencontainers.image.description="MobilityTrack API (fictional) from support-incident-triage-lab" \
      org.opencontainers.image.licenses="MIT"
# libpq5: client library for psycopg's pure-Python implementation (reporting replica sync)
RUN apt-get update \
 && apt-get install -y --no-install-recommends libpq5 \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 --shell /usr/sbin/nologin app
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PSYCOPG_IMPL=python \
    API_BIND=0.0.0.0 \
    API_PORT=8000
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY triage_lab ./triage_lab
COPY docs/kb ./docs/kb
COPY monitoring ./monitoring
# /app itself is writable (seed recreates logs/), the code under it stays root-owned and read-only
RUN mkdir -p data logs run && chown app:app /app && chown -R app:app data logs run
USER app
EXPOSE 8000
HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=5 \
  CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"]
CMD ["python", "-m", "triage_lab", "serve"]
