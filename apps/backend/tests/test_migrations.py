import os
from pathlib import Path
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Dedicated PostgreSQL test database required")
def test_migration_roundtrip(monkeypatch):
    url = os.environ["TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", url)
    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    engine = create_engine(url)
    assert not set(inspect(engine).get_table_names()) - {"alembic_version"}, "Test database must be empty"
    try:
        command.upgrade(config, "head")
        assert {"workspace", "membership"} <= set(inspect(engine).get_table_names())
        command.downgrade(config, "base")
        assert "workspace" not in inspect(engine).get_table_names()
        command.upgrade(config, "head")
    finally:
        command.downgrade(config, "base")
        engine.dispose()
