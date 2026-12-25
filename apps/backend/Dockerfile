FROM ghcr.io/astral-sh/uv:0.13.4@sha256:9f130421e930bfbdc563c00740466603f8723158e90297d07957c2294640262b AS uv
FROM python:3.12.16-alpine3.24@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89 AS runtime
# Security updates on top of the pinned base image. No exact versions: Alpine removes a version once a newer one
# is out, which would break the build. Build with --pull --no-cache for a release; the image scan checks the result.
RUN apk upgrade --no-cache

FROM runtime AS dependencies
WORKDIR /app
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --extra mcp

FROM runtime
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY --from=dependencies /app/.venv /app/.venv
COPY alembic.ini ./
COPY projectboard ./projectboard
COPY migrations ./migrations
RUN /usr/local/bin/python -m pip uninstall -y pip \
    && addgroup -S -g 10001 app && adduser -S -D -H -u 10001 -G app app \
    && mkdir -p /run/projectboard && chown 10001:10001 /run/projectboard && chmod 0700 /run/projectboard
USER 10001:10001
EXPOSE 8000
# Several worker processes, so a slow request (JWKS fetch, provider call) does not hold up the others.
# uvicorn reads WEB_CONCURRENCY; override it per host. The app keeps no state in process memory.
ENV WEB_CONCURRENCY=2
# PB-1305: workers share Prometheus samples through this directory; it is emptied at every start so a restart
# never adds old counts. The app writes its own access log (route templates, request ID), so uvicorn's is off.
ENV PROMETHEUS_MULTIPROC_DIR=/tmp/projectboard-metrics
# PB-2101: nginx passes the visitor's address in X-Forwarded-For. uvicorn believes that header only from these
# networks (the Compose network); set the variable to nginx' exact address where the API port is reachable by others.
ENV FORWARDED_ALLOW_IPS=127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16
CMD ["sh", "-c", "rm -rf \"$PROMETHEUS_MULTIPROC_DIR\" && mkdir -p \"$PROMETHEUS_MULTIPROC_DIR\" && exec uvicorn projectboard.main:app --host 0.0.0.0 --port 8000 --no-access-log --proxy-headers"]
