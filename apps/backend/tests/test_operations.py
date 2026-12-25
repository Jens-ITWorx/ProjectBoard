from fastapi.testclient import TestClient
from projectboard.main import app

def test_operational_headers_and_metrics():
    c=TestClient(app)
    r=c.get("/health/live")
    assert r.status_code==200
    assert r.headers["X-Request-ID"]
    assert r.headers["X-Content-Type-Options"]=="nosniff"
    assert "projectboard_http_requests_total" in c.get("/metrics").text

def test_rate_limit_token_churn(monkeypatch):
    from types import SimpleNamespace
    from projectboard import operations
    # Keep the six requests in one fixed minute even on a busy runner.
    clock = SimpleNamespace(monotonic=lambda: 119.99)
    monkeypatch.setattr(operations, "time", clock)
    monkeypatch.setattr(operations,"limit",1)
    operations.buckets.clear()
    c=TestClient(app)
    try:
        for i in range(5):
            assert c.get("/api/v1/me",headers={"Authorization":f"Bearer invalid-{i}"}).status_code!=429
        r=c.get("/api/v1/me",headers={"Authorization":"Bearer invalid-new"})
        assert r.status_code==429
        assert r.headers["Retry-After"]=="60"
        clock.monotonic = lambda: 120.0
        assert c.get("/api/v1/me", headers={"Authorization":"Bearer invalid-new"}).status_code != 429
    finally:operations.buckets.clear()
