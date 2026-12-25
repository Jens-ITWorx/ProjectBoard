import json
import logging

from fastapi.testclient import TestClient

from projectboard import observability
from projectboard.main import app
from tests.test_core_api import client  # noqa: F401  (fixture)


class Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []
        self.setFormatter(observability.JsonFormatter())

    def emit(self, record):
        self.lines.append(json.loads(self.format(record)))


def capture():
    handler = Capture()
    observability.log.addHandler(handler)
    observability.log.setLevel(logging.DEBUG)
    return handler


def release(handler):
    observability.log.removeHandler(handler)
    observability.log.setLevel(logging.INFO)


def test_request_id_is_generated_kept_or_replaced():
    http = TestClient(app)
    generated = http.get("/health/live").headers["X-Request-ID"]
    assert len(generated) == 32
    assert http.get("/health/live", headers={"X-Request-ID": "abcdef1234567890"}).headers["X-Request-ID"] == "abcdef1234567890"
    # Anything that is not a short token is replaced, so it never reaches the log as given.
    replaced = http.get("/health/live", headers={"X-Request-ID": "bad id\nwith newline"}).headers["X-Request-ID"]
    assert replaced != "bad id\nwith newline" and len(replaced) == 32


def test_access_log_has_route_template_and_no_query_or_ids(client):  # noqa: F811
    http, wid = client
    handler = capture()
    try:
        response = http.get(f"/api/v1/workspaces/{wid}/projects?q=geheim", headers={"X-Request-ID": "trace-0001"})
    finally:
        release(handler)
    line = next(entry for entry in handler.lines if entry.get("request_id") == "trace-0001")
    assert line["route"] == "/api/v1/workspaces/{wid}/projects"
    assert line["method"] == "GET" and line["status"] == response.status_code and line["level"] == "info"
    assert isinstance(line["duration_ms"], float)
    text = json.dumps(handler.lines)
    assert "geheim" not in text and wid not in text and "Authorization" not in text


def test_health_checks_log_at_debug_and_unknown_paths_share_one_label():
    http = TestClient(app)
    handler = capture()
    try:
        http.get("/health/live")
        http.get("/no/such/path/123")
    finally:
        release(handler)
    levels = {entry["route"]: entry["level"] for entry in handler.lines}
    assert levels["/health/live"] == "debug"
    assert levels["unmatched"] == "info"
    assert "/no/such/path/123" not in json.dumps(handler.lines)


def test_metrics_count_requests_per_route_template(client):  # noqa: F811
    http, wid = client
    http.get(f"/api/v1/workspaces/{wid}/projects")
    body = http.get("/metrics")
    assert body.status_code == 200
    assert body.headers["content-type"].startswith("text/plain")
    text = body.text
    assert 'projectboard_http_requests_total{method="GET",route="/api/v1/workspaces/{wid}/projects",status="200"}' in text
    assert "projectboard_http_request_duration_seconds_bucket" in text
    assert wid not in text


def test_metrics_are_not_in_the_public_api_schema():
    assert "/metrics" not in app.openapi()["paths"]


def test_access_log_and_metrics_count_database_queries(client):  # noqa: F811
    """PB-0902: queries and database time per request, so an N+1 shows up in the log and the metrics."""
    http, wid = client
    handler = capture()
    try:
        http.get(f"/api/v1/workspaces/{wid}/projects", headers={"X-Request-ID": "trace-db-01"})
        http.get("/health/live", headers={"X-Request-ID": "trace-db-02"})
    finally:
        release(handler)
    lines = {entry["request_id"]: entry for entry in handler.lines}
    assert lines["trace-db-01"]["db_queries"] >= 1 and lines["trace-db-01"]["db_ms"] >= 0
    assert lines["trace-db-02"]["db_queries"] == 0
    text = http.get("/metrics").text
    assert 'projectboard_db_queries_per_request_count{method="GET",route="/api/v1/workspaces/{wid}/projects"}' in text
