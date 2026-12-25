import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from projectboard import comments, core, detail_routes, issue_routes, issue_sync, workspaces
from projectboard.context_changes import ContextChange
from projectboard.core import NewTask, TaskUpdate
from projectboard.core_models import Project, Task
from projectboard.issue_models import IssueSync, TaskComment, TaskIssueLink
from projectboard.models import Membership, Workspace
from projectboard.repository_models import ProjectRepository, Repository
from gitea_fake import BASE, FakeGitea

NOW = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Dedicated PostgreSQL required")
def test_issue_sync_on_postgresql(monkeypatch):
    url = os.environ["TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", url)
    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    engine = create_engine(url)
    assert not set(inspect(engine).get_table_names()) - {"alembic_version"}
    factory = sessionmaker(bind=engine)
    for module in (comments, core, detail_routes, workspaces, issue_routes):
        monkeypatch.setattr(module, "session_factory", lambda: factory)
    fake = FakeGitea()
    gitea = fake.client(monkeypatch)
    try:
        command.upgrade(config, "head")
        with factory() as db, db.begin():
            w = Workspace(name="Issues")
            db.add(w); db.flush()
            db.add(Membership(workspace_id=w.id, subject="owner", role="owner"))
            p = Project(workspace_id=w.id, key="PB", name="P", next_task_number=1)
            r = Repository(workspace_id=w.id, provider="gitea", instance=BASE, external_id="9", full_name="owner/repo",
                           default_branch="main", private=True)
            db.add_all([p, r]); db.flush()
            db.add(ProjectRepository(project_id=p.id, repository_id=r.id))
            pid, rid = p.id, r.id
        assert issue_routes.enable_issue_sync(pid, issue_routes.IssueSyncInput(repository_id=rid), "owner")["enabled"]

        def run(minutes):
            with factory() as db, db.begin():
                db.get(IssueSync, pid).sync_after = None
            return issue_sync.sync_once(now=NOW + timedelta(minutes=minutes), gitea=gitea, factory=factory)

        task = core.create_task(pid, NewTask(title="Journal driven"), "owner")
        tid = task["id"]
        detail_routes.add_item(pid, tid, detail_routes.Item(title="Check"), "owner", None)
        assert run(0)
        with factory() as db:
            link = db.get(TaskIssueLink, tid)
            number = link.issue_number
            assert link.state == "linked"
            cursor = db.get(IssueSync, pid).cursor
            assert cursor == db.scalar(select(ContextChange.seq).where(ContextChange.project_id == pid).order_by(ContextChange.seq.desc()).limit(1))

        # A REST edit reaches Gitea through the trigger-maintained journal.
        core.update_task(pid, tid, TaskUpdate(title="Journal driven v2", status="ready"), "owner", None)
        run(1)
        assert fake.issues[number]["title"] == "Journal driven v2"
        assert fake.status(number) == ["status/ready"]

        # A Gitea edit lands once; the follow-up pass writes nothing back.
        fake.issues[number]["body"] = fake.issues[number]["body"].replace("- [ ] Check", "- [x] Check")
        run(2)
        writes = len(fake.writes)
        run(3)
        assert len(fake.writes) == writes
        with factory() as db:
            assert db.scalar(select(Task).where(Task.id == tid)).status == "ready"
            assert "issue_sync" not in set(db.scalars(select(ContextChange.entity).where(ContextChange.project_id == pid)))

        # Closing the issue asks a person; it never finishes the task (PB-2102).
        fake.issues[number]["state"] = "closed"
        run(3.5)
        with factory() as db:
            assert db.get(Task, tid).status == "verification"
        assert fake.issues[number]["state"] == "closed"

        # Only one worker claims a due project at a time.
        with factory() as db, db.begin():
            db.get(IssueSync, pid).sync_after = None
        barrier = Barrier(2)

        def claim(_):
            barrier.wait(timeout=10)
            return issue_sync.claim(factory, BASE, NOW + timedelta(minutes=4), timedelta(minutes=1))

        with ThreadPoolExecutor(max_workers=2) as pool:
            claims = list(pool.map(claim, range(2)))
        assert claims.count(None) == 1 and pid in claims
        with factory() as db, db.begin():
            db.get(IssueSync, pid).lease_until = None

        # The database refuses a second link to the same issue.
        other = core.create_task(pid, NewTask(title="Other"), "owner")
        with pytest.raises(IntegrityError):
            with factory() as db, db.begin():
                db.add(TaskIssueLink(task_id=other["id"], repository_id=rid, issue_number=number, state="linked"))

        posted = comments.add_comment(pid, tid, comments.CommentIn(body="Evidence: CI green"), "owner", None)
        assert posted["issue_state"] == "pending" and posted["own"]
        run(5)
        assert [c["body"].splitlines()[0] for c in fake.comments[number]] == ["Evidence: CI green"]
        with factory() as db:
            assert db.scalar(select(TaskComment.issue_state)) == "posted"
            assert db.get(TaskIssueLink, other["id"]).issue_number is not None
    finally:
        command.downgrade(config, "base")
        engine.dispose()
