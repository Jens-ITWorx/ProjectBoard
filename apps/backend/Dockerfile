FROM ghcr.io/astral-sh/uv:0.13.4@sha256:9f130421e930bfbdc563c00740466603f8723158e90297d07957c2294640262b AS uv
FROM python:3.12.16-alpine3.24@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89 AS runtime
RUN apk add --no-cache busybox=1.37.0-r32 busybox-binsh=1.37.0-r32 ssl_client=1.37.0-r32 \
    libcrypto3=3.5.10-r0 libssl3=3.5.10-r0 krb5-libs=1.22.3-r0 zlib=1.4-r0 sqlite-libs=3.54.1-r0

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
CMD ["uvicorn", "projectboard.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
