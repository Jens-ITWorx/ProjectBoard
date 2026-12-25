"""PB-2104: retention deletes nothing by default and never history written by people."""
from datetime import datetime, timedelta, timezone
from threading import Event

import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import projectboard.main  # noqa: F401  (registers every table)
from projectboard import integration_worker, retention
from projectboard.context_changes import ContextChange
from projectboard.core_models import Project
from projectboard.database import Base
from projectboard.integration_models import Integration, SyncRun
from projectboard.models import Workspace
from projectboard.ux_models import NotificationRead

NOW = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)


@pytest.fixture
def world(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(retention, "session_factory", lambda: factory)
    for name in (retention.CONTEXT_DAYS, retention.SYNC_RUN_DAYS):
        monkeypatch.delenv(name, raising=False)
    with factory() as db, db.begin():
        workspace = Workspace(name="W")
        db.add(workspace)
        db.flush()
        project = Project(workspace_id=workspace.id, key="PB", name="P")
        db.add(project)
        db.flush()
        integration = Integration(project_id=project.id, source="repopulse")
        db.add(integration)
        db.flush()
        ids = project.id, integration.id
    yield factory, *ids
    engine.dispose()


def journal(factory, project, entity, age, count=1):
    with factory() as db, db.begin():
        rows = [ContextChange(project_id=project, entity=entity, operation="insert", record={},
                              recorded_at=None if age is None else NOW - timedelta(days=age)) for _ in range(count)]
        db.add_all(rows)
        db.flush()
        return [row.seq for row in rows]


def remaining(factory):
    with factory() as db:
        return dict(db.execute(select(ContextChange.entity, func.count()).group_by(ContextChange.entity)).all())


def test_nothing_is_deleted_by_default(world, monkeypatch):
    factory, project, _ = world
    journal(factory, project, "repository_activity", 400, 5)
    journal(factory, project, "task", 1)
    assert retention.prune(now=NOW) is False
    for value in ("0", "", "-3", "ten", "1.5"):
        monkeypatch.setenv(retention.CONTEXT_DAYS, value)
        assert retention.prune(now=NOW) is False
    assert remaining(factory) == {"repository_activity": 5, "task": 1}


def test_context_retention_keeps_human_history_recent_rows_and_the_newest_entry(world, monkeypatch):
    factory, project, _ = world
    journal(factory, project, "task", 400, 2)
    journal(factory, project, "task_comment", 400, 2)
    old, *_ = journal(factory, project, "repository_activity", 400, 7)
    journal(factory, project, "ecosystem_event", 91, 3)
    journal(factory, project, "ecosystem_event", None, 1)
    journal(factory, project, "repository_activity", 89, 4)
    last, = journal(factory, project, "ecosystem_event", 200)
    with factory() as db, db.begin():
        db.add(NotificationRead(project_id=project, subject="alice", seq=old))
        db.add(NotificationRead(project_id=project, subject="alice", seq=last))
    monkeypatch.setenv(retention.CONTEXT_DAYS, "90")
    beats = []
    assert retention.prune(now=NOW, batch=4, max_batches=2, pulse=lambda: beats.append(1)) is True
    assert remaining(factory)["repository_activity"] + remaining(factory)["ecosystem_event"] == 16 - 8
    assert len(beats) == 2
    assert retention.prune(now=NOW, batch=4, max_batches=2) is False
    assert remaining(factory) == {"task": 2, "task_comment": 2, "ecosystem_event": 2, "repository_activity": 4}
    with factory() as db:
        assert list(db.scalars(select(NotificationRead.seq))) == [last]


def test_sync_run_retention_keeps_the_newest_run_per_result(world, monkeypatch):
    factory, _, integration = world
    with factory() as db, db.begin():
        for age, state in ((60, "success"), (50, "success"), (45, "failed"), (40, "failed"), (2, "success"), (1, "success")):
            at = NOW - timedelta(days=age)
            db.add(SyncRun(integration_id=integration, started_at=at, finished_at=at, state=state, accepted=0))
    monkeypatch.setenv(retention.SYNC_RUN_DAYS, "30")
    assert retention.prune(now=NOW) is False
    with factory() as db:
        kept = sorted((state, (NOW - (at if at.tzinfo else at.replace(tzinfo=timezone.utc))).days)
                      for at, state in db.execute(select(SyncRun.started_at, SyncRun.state)))
    assert kept == [("failed", 40), ("success", 1), ("success", 2)]


def test_stop_ends_a_pass_and_failures_do_not_stop_the_worker(world, monkeypatch):
    factory, project, _ = world
    journal(factory, project, "repository_activity", 400, 5)
    monkeypatch.setenv(retention.CONTEXT_DAYS, "90")
    stop = Event()
    stop.set()
    assert retention.prune(stop, now=NOW) is False
    assert remaining(factory) == {"repository_activity": 5}

    def broken(_):
        raise RuntimeError("fixture")

    assert integration_worker.run_maintenance(broken, stop) == 3600
    assert integration_worker.run_maintenance(lambda _: True, stop) == 60
