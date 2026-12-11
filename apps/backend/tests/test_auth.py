from fastapi.testclient import TestClient
from projectboard.main import app

def test_missing_token():
    assert TestClient(app).get("/api/v1/workspaces").status_code == 401

def test_unconfigured_auth(monkeypatch):
    monkeypatch.delenv("OIDC_ISSUER", raising=False)
    assert TestClient(app).get("/api/v1/me", headers={"Authorization":"Bearer invalid"}).status_code == 503
