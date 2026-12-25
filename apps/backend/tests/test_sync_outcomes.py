"""PB-2104: failed syncs leave a reason, slow down and never look healthy."""
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.orm.attributes import set_committed_value
from sqlalchemy.pool import StaticPool

import projectboard.main  # noqa: F401  (registers every table)
from projectboard import integration_sync, reconcile, worker_health
from projectboard.activity_models import RepositoryActivity
from projectboard.core_models import Project
from projectboard.database import Base
from projectboard.integration_models import Integration, SyncRun
from projectboard.models import Workspace
from projectboard.repository_models import ProjectRepository, Repository

BASE = "https://git.fixture.invalid"
NOW = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
STEP = timedelta(minutes=5)
PARTS = {"commits": [{"sha": "a1", "commit": {"message": "First"}}],
         "pulls": [{"number": 1, "title": "Change", "state": "open"}],
         "releases": [{"id": 7, "name": "1.0", "tag_name": "v1", "draft": False}]}


def utc(value):
    return value if value is None or value.tzinfo else value.replace(tzinfo=timezone.utc)


@pytest.fixture
def factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine)
    engine.dispose()


@pytest.fixture
def project(factory):
    with factory() as db, db.begin():
        workspace = Workspace(name="W")
        db.add(workspace)
        db.flush()
        row = Project(workspace_id=workspace.id, key="PB", name="P")
        db.add(row)
        db.flush()
        return workspace.id, row.id


class Provider:
    """Answers for one repository: a list per part, or an HTTP status for a part or for the repository itself."""

    def __init__(self):
        self.answers = dict(PARTS)
        self.repository = 200
        self.calls = []

    def __call__(self, request):
        self.calls.append(request.url.path)
        part = request.url.path.removeprefix("/api/v1/repos/owner/repo").strip("/")
        answer = self.answers.get(part, self.repository)
        if isinstance(answer, int):
            return httpx.Response(answer, content=b"{}" if answer == 200 else b"private detail")
        return httpx.Response(200, content=json.dumps(answer if request.url.params["page"] == "1" else []))


@pytest.fixture
def world(factory, project, monkeypatch):
    provider = Provider()
    monkeypatch.setenv("GITEA_BASE_URL", BASE)
    monkeypatch.setenv("GITEA_TOKEN", "fixture")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setattr(reconcile, "session_factory", lambda: factory)
    client = httpx.Client
    monkeypatch.setattr(reconcile.httpx, "Client",
                        lambda **options: client(transport=httpx.MockTransport(provider)))
    with factory() as db, db.begin():
        repo = Repository(workspace_id=project[0], provider="gitea", instance=BASE, external_id="9",
                          full_name="owner/repo", default_branch="main", private=True)
        db.add(repo)
        db.flush()
        db.add(ProjectRepository(project_id=project[1], repository_id=repo.id))
        rid = repo.id

    def state():
        with factory() as db:
            return db.get(Repository, rid)

    def aware(repo, *_):
        # SQLite returns times without a zone; the worker compares them with the lease it was given.
        for name in ("synced_at", "sync_after", "sync_lease_until"):
            if repo.__dict__.get(name) is not None:
                set_committed_value(repo, name, utc(repo.__dict__[name]))

    provider.state = state
    provider.factory = factory
    provider.rid = rid
    for moment in ("load", "refresh"):
        event.listen(Repository, moment, aware)
    yield provider
    for moment in ("load", "refresh"):
        event.remove(Repository, moment, aware)


def test_disabled_pulls_do_not_hold_back_the_repository(world):
    world.answers["pulls"] = 404
    assert reconcile.reconcile_once(now=NOW)
    repo = world.state()
    assert repo.synced_at == NOW
    assert (repo.last_error, repo.last_error_status, repo.sync_failures) == (None, None, 0)
    with world.factory() as db:
        assert set(db.scalars(select(RepositoryActivity.kind))) == {"commits", "releases"}
    # The other parts already prove that the repository is readable, so it is not asked for again.
    assert "/api/v1/repos/owner/repo" not in world.calls


def test_disabled_parts_next_to_a_temporary_failure_are_told_apart(world):
    world.answers.update(commits=503, pulls=404, releases=404)
    assert reconcile.reconcile_once(now=NOW)
    repo = world.state()
    assert repo.synced_at is None
    assert (repo.last_error, repo.last_error_status, repo.sync_failures) == ("commits: HTTP 503", 503, 0)
    assert world.calls[-1] == "/api/v1/repos/owner/repo"


def test_empty_repository_is_not_an_error(world):
    world.answers.update(commits=409, pulls=[], releases=[])
    assert reconcile.reconcile_once(now=NOW)
    repo = world.state()
    assert repo.synced_at == NOW and repo.last_error is None


def test_missing_repository_is_recorded_and_polled_less_and_less(world):
    world.answers = dict.fromkeys(PARTS, 404)
    world.repository = 404
    now, waits = NOW, []
    for _ in range(12):
        assert reconcile.reconcile_once(now=now)
        repo = world.state()
        waits.append(repo.sync_after - now)
        now = repo.sync_after
    assert waits[:4] == [STEP, 2 * STEP, 4 * STEP, 8 * STEP]
    assert waits[-1] == timedelta(hours=24) == max(waits)
    assert (repo.last_error, repo.last_error_status, repo.sync_failures) == ("commits: HTTP 404", 404, 12)
    assert repo.synced_at is None and "private" not in repo.last_error

    world.answers, world.repository = dict(PARTS), 200
    assert reconcile.reconcile_once(now=now)
    repo = world.state()
    assert (repo.last_error, repo.last_error_status, repo.sync_failures) == (None, None, 0)
    assert repo.synced_at == now and repo.sync_after == now + STEP


def test_temporary_outage_backs_off_for_an_hour_at_most(world):
    world.answers = dict.fromkeys(PARTS, 502)
    now = NOW
    for _ in range(8):
        assert reconcile.reconcile_once(now=now)
        repo = world.state()
        wait, now = repo.sync_after - now, repo.sync_after
    assert wait == timedelta(hours=1) and repo.last_error_status == 502


def test_webhook_during_a_failed_pass_keeps_its_earlier_turn(world, monkeypatch):
    world.answers = dict.fromkeys(PARTS, 404)
    world.repository = 404
    assert reconcile.reconcile_once(now=NOW)
    original = reconcile.repository_available

    def webhook(*args):
        with world.factory() as db, db.begin():
            db.get(Repository, world.rid).sync_after = NOW + STEP + timedelta(seconds=1)
        return original(*args)

    monkeypatch.setattr(reconcile, "repository_available", webhook)
    assert reconcile.reconcile_once(now=NOW + STEP)
    assert world.state().sync_after == NOW + STEP + timedelta(seconds=1)


def test_unlinked_repository_is_not_polled(world):
    with world.factory() as db, db.begin():
        db.delete(db.scalar(select(ProjectRepository)))
    assert not reconcile.reconcile_once(now=NOW)
    assert world.calls == []


@pytest.fixture
def integrations(factory, project, monkeypatch):
    monkeypatch.setattr(integration_sync, "session_factory", lambda: factory)
    monkeypatch.delenv("PROJECTBOARD_INTEGRATION_STALE_AFTER", raising=False)

    def add(source, age=None, enabled=True):
        with factory() as db, db.begin():
            row = Integration(project_id=project[1], source=source, enabled=enabled)
            db.add(row)
            db.flush()
            for hours in ([] if age is None else [age, age + 5]):
                at = NOW - timedelta(hours=hours)
                db.add(SyncRun(integration_id=row.id, started_at=at, finished_at=at, state="success", accepted=0))
            return row.id

    return add


def test_overdue_integrations_ignore_disabled_new_and_archived(integrations, factory, project, monkeypatch):
    late = integrations("repopulse", 2)
    integrations("servicemap", 0.5)
    integrations("modelforge", 40, enabled=False)
    integrations("projectbrain")
    assert integration_sync.overdue_integrations(NOW) == [(late, "repopulse")]
    monkeypatch.setenv("PROJECTBOARD_INTEGRATION_STALE_AFTER", str(3 * 3600))
    assert integration_sync.overdue_integrations(NOW) == []
    monkeypatch.setenv("PROJECTBOARD_INTEGRATION_STALE_AFTER", "not a number")
    with factory() as db, db.begin():
        db.get(Project, project[1]).status = "archived"
    assert integration_sync.overdue_integrations(NOW) == []


def test_overdue_report_reaches_the_health_probe(integrations, factory, monkeypatch, tmp_path, caplog):
    monkeypatch.setenv("PROJECTBOARD_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(worker_health.sys, "argv", ["worker_health", "integration"])
    late = integrations("repopulse", 2)
    report = integration_sync.OverdueReport(lambda count: worker_health.report_overdue("integration", count))

    def probe():
        worker_health.heartbeat("integration")
        with pytest.raises(SystemExit) as stopped:
            worker_health.main()
        return stopped.value.code

    assert probe() == 0
    caplog.set_level("INFO")
    report(NOW)
    assert "1 enabled integrations without a recent run" in probe()
    report(NOW + timedelta(minutes=5))
    assert len(caplog.records) == 1 and "repopulse: 1" in caplog.text
    report(NOW + timedelta(hours=1))
    assert len(caplog.records) == 2
    with factory() as db, db.begin():
        db.add(SyncRun(integration_id=late, started_at=NOW, finished_at=NOW, state="success", accepted=0))
    report(NOW + timedelta(minutes=1))
    assert probe() == 0 and "recent run again" in caplog.records[-1].message


def test_long_round_keeps_the_heartbeat_going(integrations, monkeypatch):
    keys = [integrations(source) for source in ("repopulse", "servicemap", "modelforge")]
    for key in keys:
        monkeypatch.setenv(f"PROJECTBOARD_INTEGRATION_{key.hex.upper()}_URL", "https://fixture.invalid")
    order = []
    monkeypatch.setattr(integration_sync, "synchronize", lambda key, **options: order.append("sync"))
    integration_sync.synchronize_all(pulse=lambda: order.append("pulse"))
    assert order == ["pulse", "sync"] * 3
