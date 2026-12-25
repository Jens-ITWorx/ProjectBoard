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


def test_ready_reuses_one_engine(monkeypatch, tmp_path):
    """PB-1204: repeated readiness checks share the process engine instead of creating one per call."""
    from projectboard import database
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'ready.db'}")
    database.engine.cache_clear()
    database.session_factory.cache_clear()
    created = []
    real = database.create_engine
    monkeypatch.setattr(database, "create_engine", lambda *a, **k: created.append(a) or real(*a, **k))
    try:
        for _ in range(5):
            assert client.get("/health/ready").json() == {"status": "ok"}
        database.session_factory()  # the request path uses the same engine
        assert len(created) == 1
    finally:
        database.engine().dispose()
        database.engine.cache_clear()
        database.session_factory.cache_clear()


def test_ready_reports_unreachable_database(monkeypatch):
    from projectboard import database
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://pb:pb@127.0.0.1:9/none")
    database.engine.cache_clear()
    try:
        response = client.get("/health/ready")
        assert response.status_code == 503 and response.json() == {"status": "unavailable"}
    finally:
        database.engine.cache_clear()
