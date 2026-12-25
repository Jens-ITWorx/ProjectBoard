import json
from uuid import uuid4

import httpx
import pytest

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
            "items": [{"id": str(page), "source": "Fixture", "reason": f"Page {page} \u20ac"}],
        }})

    client = httpx.Client
    monkeypatch.setattr(native_adapters.httpx, "Client", lambda **options: client(
        transport=httpx.MockTransport(handle), **options
    ))
    events = native_adapters.fetch("projectbrain", integration_id)
    assert [event.reference for event in events] == ["1", "2"]
    assert [event.summary for event in events] == ["Page 1 \u20ac", "Page 2 \u20ac"]
    assert paths == ["/api/auth/login", "/api/projects/sample/evidence",
                     "/api/projects/sample/evidence", "/api/auth/logout"]

    limit = 3 + sum(len(e.model_dump_json().encode()) for e in events)
    monkeypatch.setattr(native_adapters, "MAX_BATCH_BYTES", limit)
    assert native_adapters.fetch("projectbrain", integration_id) == events
    packed = native_adapters.fetch("projectbrain", integration_id, packed=True)
    assert [(key, kind, json.loads(body)) for key, kind, body in packed] == [
        (e.external_id, e.kind, e.model_dump()) for e in events]
    monkeypatch.setattr(native_adapters, "MAX_BATCH_BYTES", limit - 1)
    with pytest.raises(ValueError, match="batch byte limit"):
        native_adapters.fetch("projectbrain", integration_id)
    assert paths[-1] == "/api/auth/logout"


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


def test_poll_spill_closes_and_detects_partial_read(monkeypatch):
    monkeypatch.setattr(native_adapters, "MEMORY_BYTES", 3)
    packed = native_adapters.PackedPoll()
    try:
        first = b'{"external_id":"a","kind":"one"}'
        second = b'{"external_id":"b","kind":"two"}'
        packed.append_encoded(first)
        packed.append_encoded(second)
        assert packed.body._rolled and list(packed)[1] == ("b", "two", second)
        assert list(packed.chunks()) == [(2, first + b"," + second)]
        assert list(packed.chunks(max_bytes=len(first) + 2)) == [(1, first), (1, second)]
        packed.body.truncate(4)
        with pytest.raises(OSError):
            list(packed)
    finally:
        packed.close()
    assert packed.body.closed


def test_wide_event_preserves_canonical_identity():
    import hashlib
    raw = {"z": [True, None, 1.25e-5, 2**90], "a": "x\n\"🌱" * 10000}
    expected = hashlib.sha256(json.dumps(["evidence", raw], sort_keys=True).encode()).hexdigest()
    assert native_adapters.external_key("evidence", raw) == expected


def test_bearer_validation_is_per_page_and_keeps_later_edits(monkeypatch):
    iid = uuid4()
    key = f"PROJECTBOARD_INTEGRATION_{iid.hex.upper()}_"
    for suffix, value in {"URL": "https://fixture.invalid", "TOKEN": "first", "TARGET": "sample"}.items():
        monkeypatch.setenv(key + suffix, value)
    seen = []
    cache = {}

    def serve(request):
        page = int(request.url.params["page"])
        tag = request.headers.get("if-none-match")
        seen.append((page, tag))
        if page == 1 and tag == '"one"':
            return httpx.Response(304)
        return httpx.Response(200, headers={"ETag": '"one"' if page == 1 else '"two"'},
                              json={"data": {"items": [{"id": page, "title": str(len(seen))}],
                                             "page": page, "hasNextPage": page == 1}})

    client = httpx.Client
    monkeypatch.setattr(native_adapters.httpx, "Client",
                        lambda **opts: client(transport=httpx.MockTransport(serve), **opts))
    first = native_adapters.fetch("projectbrain", iid, page_cache=cache)
    second = native_adapters.fetch("projectbrain", iid, page_cache=cache)
    assert first[0] == second[0] and first[1].external_id != second[1].external_id
    monkeypatch.setenv(key + "TOKEN", "rotated")
    native_adapters.fetch("projectbrain", iid, page_cache=cache)
    assert seen == [(1, None), (2, None), (1, '"one"'), (2, '"two"'), (1, None), (2, None)]
