"""Request IDs, one access log line per request and Prometheus metrics (PB-1305).

- Every response carries ``X-Request-ID``. A well-formed ID from the caller (nginx sets one per request) is kept,
  anything else is replaced, so the ID never carries arbitrary input into the logs.
- The access log is one JSON line on stdout per request: request ID, method, route *template* (``/projects/{pid}``,
  never the concrete path or query string, so no search terms or IDs leak), status and duration. Health checks and
  metrics scrapes log at DEBUG. No headers, tokens, bodies or subjects are logged.
- ``GET /metrics`` serves Prometheus text format. It is reachable inside the Compose network only: nginx forwards
  ``/api/`` and nothing else. With several uvicorn workers each worker writes its samples to
  ``PROMETHEUS_MULTIPROC_DIR`` and a scrape sums them, so the numbers cover the whole container.
"""
import json
import logging
import os
import re
import sys
import time
import uuid
from contextvars import ContextVar

from fastapi import APIRouter, Response
from sqlalchemy import event
from sqlalchemy.engine import Engine
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram, generate_latest
from prometheus_client import REGISTRY, multiprocess

HEADER = "X-Request-ID"
_VALID_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
QUIET_ROUTES = {"/health/live", "/health/ready", "/metrics"}

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
# PB-0902: [queries, seconds] spent in the database by the current request. A mutable list, because sync routes run
# in a worker thread with a copy of the context: they see the same list and add to it.
db_usage: ContextVar[list | None] = ContextVar("db_usage", default=None)

REQUESTS = Counter("projectboard_http_requests_total", "HTTP requests handled", ["method", "route", "status"])
DURATION = Histogram(
    "projectboard_http_request_duration_seconds",
    "Time to produce a response",
    ["method", "route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)

DB_QUERIES = Histogram(
    "projectboard_db_queries_per_request",
    "SQL statements executed for one request",
    ["method", "route"],
    buckets=(1, 2, 3, 5, 8, 13, 21, 34, 55, 100),
)

log = logging.getLogger("projectboard.access")


@event.listens_for(Engine, "before_cursor_execute")
def _query_started(conn, cursor, statement, parameters, context, executemany):
    # One statement at a time per connection; a failed statement is simply overwritten by the next one.
    conn.info["projectboard_started"] = time.perf_counter()


@event.listens_for(Engine, "after_cursor_execute")
def _query_finished(conn, cursor, statement, parameters, context, executemany):
    usage = db_usage.get()
    if usage is not None:
        usage[0] += 1
        usage[1] += time.perf_counter() - conn.info.get("projectboard_started", time.perf_counter())


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line = {"ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"), "level": record.levelname.lower(), "msg": record.getMessage()}
        line.update(getattr(record, "fields", {}))
        return json.dumps(line, separators=(",", ":"))


def configure_logging() -> None:
    if log.handlers:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    log.addHandler(handler)
    log.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())
    log.propagate = False


def incoming_id(value: str | None) -> str:
    return value if value and _VALID_ID.fullmatch(value) else uuid.uuid4().hex


def route_of(scope) -> str:
    # The matched route's template keeps label cardinality bounded; unknown paths share one label.
    route = scope.get("route")
    return getattr(route, "path", None) or "unmatched"


class Middleware:
    """Pure ASGI, so it sees the route the router matched (it shares the request scope) and adds no task hop."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        raw = headers.get(HEADER.lower().encode())
        rid = incoming_id(raw.decode("latin-1") if raw else None)
        token = request_id.set(rid)
        usage = [0, 0.0]
        usage_token = db_usage.set(usage)
        started = time.perf_counter()
        status = 500

        async def send_with_id(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message = {**message, "headers": [*message.get("headers", []), (HEADER.lower().encode(), rid.encode())]}
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            elapsed = time.perf_counter() - started
            route = route_of(scope)
            method = scope["method"]
            REQUESTS.labels(method, route, str(status)).inc()
            DURATION.labels(method, route).observe(elapsed)
            DB_QUERIES.labels(method, route).observe(usage[0])
            level = logging.DEBUG if route in QUIET_ROUTES else (logging.ERROR if status >= 500 else logging.INFO)
            log.log(
                level,
                "request",
                extra={"fields": {"request_id": rid, "method": method, "route": route, "status": status, "duration_ms": round(elapsed * 1000, 1),
                                   "db_queries": usage[0], "db_ms": round(usage[1] * 1000, 1)}},
            )
            db_usage.reset(usage_token)
            request_id.reset(token)


router = APIRouter()


@router.get("/metrics", include_in_schema=False)
def metrics() -> Response:
    if os.getenv("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
    else:
        registry = REGISTRY
    return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)
