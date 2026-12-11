from datetime import datetime, timedelta, timezone
from uuid import UUID
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
import projectboard.main  # noqa: F401  (registers every table)
from projectboard import issue_sync
from projectboard.context_changes import ContextChange
from projectboard.core_models import Project, Task
from projectboard.database import Base
from projectboard.issue_models import IssueSync, TaskComment, TaskIssueLink
from projectboard.issue_sync import issue_state, merge, parse_body, render_body
from projectboard.models import Workspace
from projectboard.repository_models import ProjectRepository, Repository
from projectboard.task_details import ChecklistItem
from gitea_fake import BASE, FakeGitea

NOW = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)


def test_body_round_trip_keeps_description_checklist_and_marker():
    task_id = UUID("12345678-1234-1234-1234-123456789abc")
    body = render_body("Text\n\nMore", [["One", True], ["Two", False]], task_id, "PB-0001")
    assert parse_body(body) == ("Text\n\nMore", [["One", True], ["Two", False]], task_id)
    assert parse_body("Plain issue\r\n- [ ] not managed") == ("Plain issue\n- [ ] not managed", None, None)


def test_merge_takes_the_changed_side_and_prefers_projectboard_on_conflict():
    base = {"title": "A", "description": "", "status": "ready", "closed": False, "checklist": [["x", False], ["y", False]]}
    local = dict(base, title="Local", checklist=[["x", True], ["y", False]])
    remote = dict(base, description="Remote", checklist=[["x", False], ["y", True]])
    merged, conflicts = merge(base, local, remote)
    assert merged == {"title": "Local", "description": "Remote", "status": "ready", "closed": False,
                      "checklist": [["x", True], ["y", True]]}
    assert conflicts == []
    merged, conflicts = merge(base, dict(base, title="L"), dict(base, title="R"))
    assert merged["title"] == "L" and conflicts == ["title"]


def test_issue_state_maps_closing_and_reopening():
    base = {"title": "A", "description": "", "status": "ready", "closed": False, "checklist": []}
    closed = {"title": "A", "body": "", "state": "closed", "labels": [{"name": "status/ready"}]}
    assert issue_state(closed, base)["status"] == "done"
    cancelled = dict(closed, labels=[{"name": "status/cancelled"}])
    assert issue_state(cancelled, base)["status"] == "cancelled"
    done = dict(base, status="done", closed=True)
    reopened = {"title": "A", "body": "", "state": "open", "labels": [{"name": "status/done"}]}
    assert issue_state(reopened, done)["status"] == "backlog"
    assert issue_state({"title": "N", "body": "", "state": "open", "labels": []})["status"] == "inbox"


@pytest.fixture
def world(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    fake = FakeGitea()
    gitea = fake.client(monkeypatch)
    with factory() as db, db.begin():
        w = Workspace(name="W")
        db.add(w); db.flush()
        p = Project(workspace_id=w.id, key="PB", name="P", next_task_number=1)
        r = Repository(workspace_id=w.id, provider="gitea", instance=BASE, external_id="9", full_name="owner/repo",
                       default_branch="main", private=True)
        db.add_all([p, r]); db.flush()
        db.add(ProjectRepository(project_id=p.id, repository_id=r.id))
        ids = {"project": p.id, "repository": r.id}

    def add_task(title, status="backlog", checklist=()):
        with factory() as db, db.begin():
            p = db.get(Project, ids["project"])
            t = Task(project_id=p.id, number=p.next_task_number, title=title, status=status, description="")
            p.next_task_number += 1
            db.add(t); db.flush()
            for item in checklist:
                db.add(ChecklistItem(task_id=t.id, title=item, done=False))
            return t.id

    def touch(task_id):
        # SQLite has no journal triggers; record the change the way PostgreSQL would.
        with factory() as db, db.begin():
            seq = (db.scalar(select(ContextChange.seq).order_by(ContextChange.seq.desc()).limit(1)) or 0) + 1
            db.add(ContextChange(seq=seq, project_id=ids["project"], entity="task", operation="UPDATE", record={"id": str(task_id)}))

    def run(minutes=0):
        with factory() as db, db.begin():
            db.get(IssueSync, ids["project"]).sync_after = None
        return issue_sync.sync_once(now=NOW + timedelta(minutes=minutes), gitea=gitea, factory=factory)

    def enable():
        with factory() as db, db.begin():
            db.add(IssueSync(project_id=ids["project"], repository_id=ids["repository"], enabled_at=NOW))

    yield type("World", (), {"factory": factory, "fake": fake, "ids": ids, "add_task": staticmethod(add_task),
                             "touch": staticmethod(touch), "run": staticmethod(run), "enable": staticmethod(enable)})
    engine.dispose()


def link_of(world, task_id):
    with world.factory() as db:
        return db.get(TaskIssueLink, task_id)


def test_initial_pass_creates_and_imports_without_duplicates(world):
    open_task = world.add_task("Write docs", "ready", ["Draft", "Review"])
    world.add_task("Old work", "done")
    existing = world.fake.add_issue("Bug from Gitea", "It breaks\n- [ ] not a managed list")
    world.fake.add_issue("Closed already", state="closed")
    world.enable()
    assert world.run()
    link = link_of(world, open_task)
    assert link.state == "linked"
    issue = world.fake.issues[link.issue_number]
    assert issue["title"] == "Write docs" and world.fake.status(link.issue_number) == ["status/ready"]
    assert "- [ ] Draft" in issue["body"] and f"projectboard:task {open_task}" in issue["body"]
    assert set(world.fake.labels) >= {"status/" + s for s in issue_sync.STATUSES}
    with world.factory() as db:
        tasks = {t.title: t for t in db.scalars(select(Task))}
        imported = tasks["Bug from Gitea"]
        assert imported.status == "inbox" and imported.import_key == "gitea:9#1"
        assert db.get(TaskIssueLink, imported.id).issue_number == existing["number"]
        assert "Closed already" not in tasks
    assert f"projectboard:task {imported.id}" in existing["body"]
    assert world.fake.status(existing["number"]) == ["status/inbox"]
    writes = len(world.fake.writes)
    assert world.run(5)
    assert len(world.fake.writes) == writes, "an unchanged pass must not write (no echo)"
    assert len(world.fake.issues) == 3


def test_gitea_edits_flow_back_and_completion_gates_apply(world):
    task_id = world.add_task("Ship", "in_progress", ["Test"])
    world.enable()
    world.run()
    number = link_of(world, task_id).issue_number
    issue = world.fake.issues[number]
    issue["title"] = "Ship it"
    issue["body"] = "More detail\n\n" + issue["body"].replace("- [ ] Test", "- [x] Test")
    world.run(1)
    with world.factory() as db:
        task = db.get(Task, task_id)
        assert task.title == "Ship it" and task.description == "More detail"
        assert [i.done for i in db.scalars(select(ChecklistItem).where(ChecklistItem.task_id == task_id))] == [True]
    writes = len(world.fake.writes)
    world.touch(task_id)
    world.run(2)
    assert len(world.fake.writes) == writes, "changes from Gitea are not written back"

    # Closing with an unchecked item keeps the task out of Done.
    with world.factory() as db, db.begin():
        db.scalars(select(ChecklistItem).where(ChecklistItem.task_id == task_id)).one().done = False
    world.touch(task_id)
    world.run(3)
    world.fake.issues[number]["state"] = "closed"
    world.run(4)
    with world.factory() as db:
        assert db.get(Task, task_id).status == "verification"
    assert world.fake.issues[number]["state"] == "closed"
    assert world.fake.status(number) == ["status/verification"]

    # Once the gates pass, closing completes the task.
    item = world.fake.issues[number]
    item["body"] = item["body"].replace("- [ ] Test", "- [x] Test")
    item["labels"] = [world.fake.label("status/done")]
    world.run(5)
    with world.factory() as db:
        assert db.get(Task, task_id).status == "done"
    world.fake.issues[number]["state"] = "open"
    world.run(6)
    with world.factory() as db:
        assert db.get(Task, task_id).status == "backlog"
    assert world.fake.status(number) == ["status/backlog"]


def test_projectboard_changes_push_and_conflicts_prefer_projectboard(world):
    task_id = world.add_task("Plan")
    world.enable()
    world.run()
    number = link_of(world, task_id).issue_number
    with world.factory() as db, db.begin():
        task = db.get(Task, task_id)
        task.description, task.status = "Decided", "ready"
    world.touch(task_id)
    world.run(1)
    assert world.fake.issues[number]["body"].startswith("Decided")
    assert world.fake.status(number) == ["status/ready"]
    with world.factory() as db, db.begin():
        db.get(Task, task_id).title = "Plan (PB)"
    world.fake.issues[number]["title"] = "Plan (Gitea)"
    world.touch(task_id)
    world.run(2)
    assert world.fake.issues[number]["title"] == "Plan (PB)"
    assert "title" in link_of(world, task_id).last_error
    with world.factory() as db, db.begin():
        db.get(Task, task_id).status = "cancelled"
    world.touch(task_id)
    world.run(3)
    assert world.fake.issues[number]["state"] == "closed"


def test_crash_after_create_adopts_issue_and_comments_post_once(world):
    task_id = world.add_task("Recover")
    world.enable()
    world.fake.fail = lambda request: request.method == "PATCH"
    with world.factory() as db, db.begin():
        db.add(TaskIssueLink(task_id=task_id, repository_id=world.ids["repository"], state="creating"))
    # Simulate an issue that was created before the worker crashed.
    world.fake.add_issue("Recover", render_body("", [], task_id, "PB-0001"))
    world.fake.fail = None
    world.run()
    assert len(world.fake.issues) == 1
    assert link_of(world, task_id).issue_number == 1
    with world.factory() as db, db.begin():
        db.add(TaskComment(task_id=task_id, author_kind="agent", body="Progress", issue_state="pending", created_at=NOW))
        db.add(TaskComment(task_id=task_id, author_kind="member", body="Retry", issue_state="posting", created_at=NOW))
    world.fake.comments[1] = []
    world.run(1)
    world.run(2)
    bodies = [c["body"] for c in world.fake.comments[1]]
    assert sorted(body.splitlines()[0] for body in bodies) == ["Progress", "Retry"]
    with world.factory() as db:
        assert {c.issue_state for c in db.scalars(select(TaskComment))} == {"posted"}


def test_provider_failure_is_retried_without_duplicates(world):
    task_id = world.add_task("Flaky")
    world.enable()
    world.fake.fail = lambda request: request.method == "POST" and request.url.path.endswith("/issues")
    world.run()
    link = link_of(world, task_id)
    assert link.state == "creating" and link.issue_number is None and "500" in link.last_error
    world.fake.fail = None
    world.run(1)
    assert link_of(world, task_id).state == "linked" and len(world.fake.issues) == 1
    with world.factory() as db:
        assert db.get(IssueSync, world.ids["project"]).last_error is None


def test_not_configured_or_not_due_does_nothing(world, monkeypatch):
    monkeypatch.delenv("GITEA_ISSUE_TOKEN", raising=False)
    assert issue_sync.sync_once(factory=world.factory) is False
    world.enable()
    world.run()
    assert issue_sync.sync_once(now=NOW, gitea=world.fake.client(monkeypatch), factory=world.factory) is False


def test_gitea_comments_come_back_once_and_follow_edits(world):
    task_id = world.add_task("Discuss")
    world.enable()
    world.run()
    number = link_of(world, task_id).issue_number
    with world.factory() as db, db.begin():
        db.add(TaskComment(task_id=task_id, author_kind="member", body="From ProjectBoard", issue_state="pending", created_at=NOW))
    world.run(1)
    reply = world.fake.make_comment(number, "Reply from Gitea", "reviewer")
    world.fake.comments[number].append(reply)
    world.run(2)
    world.run(3)
    with world.factory() as db:
        rows = list(db.scalars(select(TaskComment).where(TaskComment.task_id == task_id).order_by(TaskComment.author_kind)))
        assert [(c.author_kind, c.author_name, c.body) for c in rows] == [
            ("gitea", "reviewer", "Reply from Gitea"), ("member", None, "From ProjectBoard")]
        assert all(c.issue_comment_id for c in rows) and {c.issue_state for c in rows} == {"posted"}
    assert len(world.fake.comments[number]) == 2, "Gitea comments are never posted back"
    reply["body"] = "Edited reply"
    world.run(4)
    with world.factory() as db:
        assert db.scalar(select(TaskComment.body).where(TaskComment.author_kind == "gitea")) == "Edited reply"
