import json
from uuid import uuid4

import httpx

from projectboard import native_adapters


def test_projectbrain_session_and_paginated_evidence(monkeypatch):
    integration_id = uuid4()
    prefix = f"PROJECTBOARD_INTEGRATION_{integration_id.hex.upper()}_"
    monkeypatch.setenv(prefix + "URL", "https://projectbrain.example")
    monkeypatch.setenv(prefix + "TARGET", "sample")
    monkeypatch.setenv(prefix + "USERNAME", "staging-reader")
    monkeypatch.setenv(prefix + "PASSWORD", "test-password")
    paths = []

    def handle(request):
        paths.append(request.url.path)
        if request.url.path == "/api/auth/login":
            assert request.method == "POST"
            assert json.loads(request.content)["username"] == "staging-reader"
            return httpx.Response(
                200,
                headers={"Set-Cookie": "projectbrain_session=test; Path=/api; Secure; HttpOnly"},
                json={"data": {"csrfToken": "csrf-fixture"}},
            )
        assert request.headers["Cookie"] == "projectbrain_session=test"
        if request.url.path == "/api/auth/logout":
            assert request.method == "POST"
            assert request.headers["X-CSRF-Token"] == "csrf-fixture"
            return httpx.Response(200)
        page = int(request.url.params["page"])
        return httpx.Response(200, json={"data": {
            "page": page,
            "hasNextPage": page == 1,
            "items": [{"id": str(page), "source": "Fixture", "reason": f"Page {page}"}],
        }})

    client = httpx.Client
    monkeypatch.setattr(native_adapters.httpx, "Client", lambda **options: client(
        transport=httpx.MockTransport(handle), **options
    ))
    events = native_adapters.fetch("projectbrain", integration_id)
    assert [event.reference for event in events] == ["1", "2"]
    assert [event.summary for event in events] == ["Page 1", "Page 2"]
    assert paths == ["/api/auth/login", "/api/projects/sample/evidence",
                     "/api/projects/sample/evidence", "/api/auth/logout"]


def test_modelforge_sync_deduplicates_poll_timestamps(monkeypatch):
    integration_id = uuid4()
    prefix = f"PROJECTBOARD_INTEGRATION_{integration_id.hex.upper()}_"
    monkeypatch.setenv(prefix + "URL", "https://modelforge.example")
    monkeypatch.setenv(prefix + "TARGET", "health")
    snapshots = iter([
        ("ready", "2026-12-03T10:00:00Z"),
        ("ready", "2026-12-03T10:01:00Z"),
        ("degraded", "2026-12-03T10:02:00Z"),
    ])

    def handle(request):
        assert request.url.path == "/api/v1/health/ready"
        status, timestamp = next(snapshots)
        return httpx.Response(200, json={"status": status, "timestamp": timestamp})

    client = httpx.Client
    monkeypatch.setattr(native_adapters.httpx, "Client", lambda **options: client(
        transport=httpx.MockTransport(handle), **options
    ))
    first, repeated, changed = [
        native_adapters.fetch("modelforge", integration_id)[0] for _ in range(3)
    ]
    assert first.external_id == repeated.external_id
    assert changed.external_id != first.external_id
    assert "timestamp" not in json.loads(first.summary)


def test_repopulse_authenticates_at_https_proxy(monkeypatch):
    integration_id = uuid4()
    prefix = f"PROJECTBOARD_INTEGRATION_{integration_id.hex.upper()}_"
    monkeypatch.setenv(prefix + "URL", "https://repopulse.example")
    monkeypatch.setenv(prefix + "TARGET", "sample")
    monkeypatch.setenv(prefix + "USERNAME", "reader")
    monkeypatch.setenv(prefix + "PASSWORD", "fixture")
    paths = []

    def handle(request):
        assert request.method == "GET"
        assert request.headers["Authorization"] == "Basic cmVhZGVyOmZpeHR1cmU="
        paths.append(request.url.path)
        if len(paths) == 1:
            return httpx.Response(200, json=[{"id": "scan-1"}])
        return httpx.Response(200, json={"findings": [{"code": "fixture", "message": "Test finding"}]})

    client = httpx.Client
    monkeypatch.setattr(native_adapters.httpx, "Client", lambda **options: client(
        transport=httpx.MockTransport(handle), **options
    ))
    events = native_adapters.fetch("repopulse", integration_id)
    assert [event.title for event in events] == ["fixture"]
    assert paths == ["/api/v1/repositories/sample/scans", "/api/v1/repositories/sample/scans/scan-1"]
