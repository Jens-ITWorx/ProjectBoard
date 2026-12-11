from fastapi.testclient import TestClient
from projectboard.main import app

client = TestClient(app)

def test_live():
    assert client.get("/health/live").json() == {"status": "ok"}

def test_ready_without_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
