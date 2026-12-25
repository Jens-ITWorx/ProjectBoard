import os
from pathlib import Path
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

PB_1201 = {
    "ix_task_plan_assignee", "ix_task_parent_id", "ix_task_dependency_prerequisite_id",
    "ix_membership_subject", "ix_task_title_trgm", "ix_task_description_trgm", "ix_project_name_trgm",
    "ix_repository_full_name_trgm",
}


def indexes(engine):
    found = set()
    for table in ("task", "task_plan", "task_dependency", "membership", "project", "repository"):
        found |= {i["name"] for i in inspect(engine).get_indexes(table)}
    return found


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
        assert {"workspace", "membership", "task_repeat"} <= set(inspect(engine).get_table_names())
        assert PB_1201 <= indexes(engine)
        names = {i["name"] for i in inspect(engine).get_indexes("context_change")}
        assert "ix_context_change_project_seq" in names and "ix_context_project_seq" not in names
        assert "resume" in {c["name"] for c in inspect(engine).get_columns("issue_sync")}
        assert "retry_after" in {c["name"] for c in inspect(engine).get_columns("task_issue_link")}
        mode = next(c for c in inspect(engine).get_columns("agent") if c["name"] == "task_mode")
        assert not mode["nullable"] and "all" in str(mode["default"])
        # PB-2104: the reason of a failed sync, and no index that another index already covers.
        outcome = {"last_error", "last_error_status", "sync_failures"}
        assert outcome <= {c["name"] for c in inspect(engine).get_columns("repository")}
        assert "ix_task_project_status_position" in indexes(engine) and "ix_task_project_status" not in indexes(engine)
        runs = {i["name"] for i in inspect(engine).get_indexes("ecosystem_sync_run")}
        assert "ix_sync_run_integration_started" in runs and "ix_ecosystem_sync_run_integration_id" not in runs
        assert "ix_notification_read_seq" in {i["name"] for i in inspect(engine).get_indexes("notification_read")}
        command.downgrade(config, "0039")
        assert not outcome & {c["name"] for c in inspect(engine).get_columns("repository")}
        assert "ix_task_project_status" in indexes(engine)
        assert "ix_ecosystem_sync_run_integration_id" in {
            i["name"] for i in inspect(engine).get_indexes("ecosystem_sync_run")}
        command.downgrade(config, "0035")
        assert "task_mode" not in {c["name"] for c in inspect(engine).get_columns("agent")}
        assert "hermes_auto" in {c["name"] for c in inspect(engine).get_columns("task")}
        command.downgrade(config, "0034")
        assert "hermes_auto" not in {c["name"] for c in inspect(engine).get_columns("task")}
        assert "claim_snapshot" not in {c["name"] for c in inspect(engine).get_columns("task_lease")}
        command.downgrade(config, "0033")
        assert "retry_after" not in {c["name"] for c in inspect(engine).get_columns("task_issue_link")}
        command.downgrade(config, "0032")
        assert "ix_context_project_seq" in {i["name"] for i in inspect(engine).get_indexes("context_change")}
        command.upgrade(config, "head")
        command.downgrade(config, "0020")
        assert not PB_1201 & indexes(engine)
        command.upgrade(config, "head")
        command.downgrade(config, "base")
        assert "workspace" not in inspect(engine).get_table_names()
        command.upgrade(config, "head")
    finally:
        command.downgrade(config, "base")
        engine.dispose()


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Dedicated PostgreSQL test database required")
def test_positions_keep_the_shown_order_without_journal_entries(monkeypatch):
    """PB-2102: existing rows are numbered as they were shown; a row written without a position goes last."""
    from sqlalchemy import select, text
    from sqlalchemy.orm import Session
    from projectboard.core_models import Project, Task
    from projectboard.models import Workspace
    from projectboard.task_details import ChecklistItem
    url = os.environ["TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", url)
    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    engine = create_engine(url)
    assert not set(inspect(engine).get_table_names()) - {"alembic_version"}, "Test database must be empty"
    try:
        command.upgrade(config, "head")
        with Session(engine) as db, db.begin():
            workspace = Workspace(name="Positions")
            db.add(workspace)
            db.flush()
            project = Project(workspace_id=workspace.id, key="PB", name="Test", next_task_number=2)
            db.add(project)
            db.flush()
            task = Task(project_id=project.id, number=1, title="Task")
            db.add(task)
            db.flush()
            db.add_all([ChecklistItem(task_id=task.id, title=f"Step {n}") for n in range(3)])
            tid = task.id
        with engine.connect() as connection:
            journal = connection.scalar(text("SELECT count(*) FROM context_change"))
        assert journal
        command.downgrade(config, "0038")
        assert "position" not in {c["name"] for c in inspect(engine).get_columns("checklist_item")}
        assert "worker_lane" not in inspect(engine).get_table_names()
        command.upgrade(config, "head")
        with Session(engine) as db, db.begin():
            assert db.scalar(text("SELECT count(*) FROM context_change")) == journal
            assert db.scalars(select(ChecklistItem.position).order_by(ChecklistItem.id)).all() == [1, 2, 3]
            db.execute(text("INSERT INTO checklist_item(id,task_id,title,done) VALUES(gen_random_uuid(),:task,'Later',false)"), {"task": tid})
            assert db.scalars(select(ChecklistItem.title).order_by(*ChecklistItem.in_order())).all()[-1] == "Later"
            assert db.scalar(text("SELECT count(*) FROM context_change")) > journal  # the triggers are back on
    finally:
        command.downgrade(config, "base")
        engine.dispose()


def test_lane_and_position_migration_postgres_ddl_offline(monkeypatch):
    from io import StringIO
    from importlib import import_module
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    mod = import_module("migrations.versions.0039_worker_lanes_and_positions")
    sql = StringIO()
    ctx = MigrationContext.configure(dialect_name="postgresql", opts={"as_sql": True, "output_buffer": sql})
    monkeypatch.setattr(mod, "op", Operations(ctx))
    mod.upgrade()
    mod.downgrade()
    output = sql.getvalue()
    assert mod.down_revision == "0038"
    assert "CREATE TABLE worker_lane" in output and "DROP TABLE worker_lane" in output
    for table in ("checklist_item", "verification_criterion"):
        assert (output.index(f"ALTER TABLE {table} DISABLE TRIGGER USER") < output.index(f"UPDATE {table} SET position")
                < output.index(f"ALTER TABLE {table} ENABLE TRIGGER USER"))
        assert f"ALTER TABLE {table} DROP COLUMN position" in output


def test_worker_migration_postgres_ddl_offline(monkeypatch):
    from io import StringIO
    from importlib import import_module
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    mod = import_module("migrations.versions.0033_worker_progress")
    sql = StringIO()
    ctx = MigrationContext.configure(dialect_name="postgresql", opts={"as_sql": True, "output_buffer": sql})
    monkeypatch.setattr(mod, "op", Operations(ctx))
    mod.upgrade()
    mod.downgrade()
    output = sql.getvalue()
    assert "DROP INDEX ix_context_project_seq" in output
    assert "CREATE INDEX ix_context_project_seq" in output
    assert "sync_after NULLS FIRST" in output
    assert "pg_notify('pb_events_ready', '')" in output
    assert output.index("RAISE EXCEPTION 'Unexpected context index definition'") < output.index("DROP INDEX")
    assert "i.indpred IS NULL" in output and "NOT i.indisunique" in output
    assert "i.indoption[1] = 0" in output


def test_deferred_issue_retry_is_additive_and_reversible(monkeypatch):
    from io import StringIO
    from importlib import import_module
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    mod = import_module("migrations.versions.0034_issue_retry")
    sql = StringIO()
    ctx = MigrationContext.configure(dialect_name="postgresql", opts={"as_sql": True, "output_buffer": sql})
    monkeypatch.setattr(mod, "op", Operations(ctx))
    mod.upgrade()
    mod.downgrade()
    assert mod.down_revision == "0033"
    assert "ADD COLUMN retry_after TIMESTAMP WITH TIME ZONE" in sql.getvalue()
    assert "DROP COLUMN retry_after" in sql.getvalue()
