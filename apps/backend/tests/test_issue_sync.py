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

    # PB-2102: even with every gate open, "done" from Gitea waits for a person in ProjectBoard.
    item = world.fake.issues[number]
    item["body"] = item["body"].replace("- [ ] Test", "- [x] Test")
    item["labels"] = [world.fake.label("status/done")]
    world.run(5)
    with world.factory() as db, db.begin():
        task = db.get(Task, task_id)
        assert task.status == "verification"
        task.status = "done"
    assert world.fake.issues[number]["state"] == "closed" and world.fake.status(number) == ["status/verification"]
    world.touch(task_id)
    world.run(5)
    assert world.fake.status(number) == ["status/done"]
    # What was decided there stays decided, whatever label someone puts on the closed issue.
    item["labels"] = [world.fake.label("status/cancelled")]
    world.run(5)
    with world.factory() as db:
        assert db.get(Task, task_id).status == "done"
    assert world.fake.status(number) == ["status/done"]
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
    world.fake.add_issue("Recover", render_body("", [], task_id, "PB-0001"), login="bot")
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


def test_changed_tasks_projects_unique_ids_inside_cursor_window(world):
    from sqlalchemy import event
    world.enable()
    first, second, excluded = [world.add_task(name) for name in ("A", "B", "C")]
    with world.factory.begin() as db:
        for seq, (kind, key, value) in enumerate([
            ("task", "id", excluded), ("task", "id", first), ("task", "id", first),
            ("checklist_item", "task_id", first), ("checklist_item", "task_id", second),
            ("other", "id", excluded), ("task", "id", excluded)
        ], 1):
            db.add(ContextChange(seq=seq, project_id=world.ids["project"], entity=kind,
                                 operation="UPDATE", record={key: str(value), "body": "x" * 10000}))
    queries = []
    event.listen(world.factory.kw["bind"], "before_cursor_execute",
                 lambda conn, cur, sql, *args: queries.append(sql))
    sync = issue_sync.Pass(world.factory, None, world.ids["project"], NOW)
    assert len(queries) == 1
    sync.cursor = 1
    assert list(sync.changed_tasks(6)) == sorted([first, second])
    assert len(queries) == 2 and " UNION " in queries[1] and "JSON_EXTRACT" in queries[1]
    from sqlalchemy.dialects import postgresql
    sql = str(sync.candidate_query(6).compile(dialect=postgresql.dialect()))
    assert " AS UUID)" in sql and " UNION " in sql and "ORDER BY candidate_id" in sql


def test_reused_comment_id_cannot_edit_another_issue(world):
    tasks = [world.add_task(title) for title in ("First", "Second")]
    world.enable()
    world.run()
    one, two = [link_of(world, task).issue_number for task in tasks]
    sync = issue_sync.Pass(world.factory, None, world.ids["project"], NOW)
    original = world.fake.make_comment(one, "Original", "reviewer")
    sync.inbound_comment(original)
    collision = world.fake.make_comment(two, "Unrelated", "reviewer")
    sync.inbound_comment(dict(collision, id=original["id"]))
    with world.factory() as db:
        assert db.execute(select(TaskComment.task_id, TaskComment.body)).all() == [(tasks[0], "Original")]


def test_page_release_and_overflow(world, monkeypatch):
    import weakref
    world.enable()
    sync = issue_sync.Pass(world.factory, None, world.ids["project"], NOW)
    monkeypatch.setattr(issue_sync, "PAGE_SIZE", 2)
    seen = []

    class Row(dict):
        pass

    def fetch(name, since, page):
        if page == 1:
            return [Row(id=1), Row(id=2)]
        assert all(ref() is None for ref in seen)
        return []

    assert sync.read_pages(fetch, lambda row: seen.append(weakref.ref(row)), "id")
    assert len(seen) == 2
    with pytest.raises(ValueError, match="page size"):
        sync.read_pages(lambda *_: [{}, {}, {}], lambda _: pytest.fail("partial page"), "number")
    monkeypatch.setattr(issue_sync, "MAX_PAGES", 1)
    assert not sync.read_pages(fetch, lambda _: None, "id")


def test_retry_candidates_are_deduplicated_before_outbound(world):
    tasks = [world.add_task(str(i)) for i in range(3)]
    world.enable()
    world.run()
    with world.factory.begin() as db:
        for task in tasks[:2]:
            db.get(TaskIssueLink, task).state = "error"
    world.touch(tasks[0])
    world.touch(tasks[2])
    sync = issue_sync.Pass(world.factory, None, world.ids["project"], NOW)
    sync.cursor = 0
    assert list(sync.changed_tasks(2)) == sorted(tasks)


def test_single_statement_worker_leases_rebind_and_expire(world):
    from types import SimpleNamespace
    from sqlalchemy import event
    from projectboard import reconcile
    world.enable()
    statements = []
    event.listen(world.factory.kw["bind"], "before_cursor_execute",
                 lambda conn, cur, sql, *args: statements.append(sql))
    interval = timedelta(seconds=30)
    def acquire(base, now):
        return reconcile.claim_repository(world.factory, {"gitea": SimpleNamespace(base=base)}, now, interval)
    assert acquire("https://other.invalid", NOW) is None
    assert acquire(BASE, NOW) == (world.ids["repository"], "gitea", "owner/repo", {}, NOW + reconcile.LEASE)
    assert acquire(BASE, NOW + interval) is None
    assert acquire(BASE, NOW + reconcile.LEASE)[0] == world.ids["repository"]
    assert issue_sync.claim(world.factory, BASE, NOW, interval) == world.ids["project"]
    assert issue_sync.claim(world.factory, BASE, NOW + interval, interval) is None
    assert issue_sync.claim(world.factory, BASE, NOW + issue_sync.LEASE, interval) == world.ids["project"]
    assert len(statements) == 7
    assert all(sql.startswith("UPDATE ") and "RETURNING" in sql for sql in statements)


def test_backlog_resumes_with_original_overlap(world, monkeypatch):
    world.enable()
    monkeypatch.setattr(issue_sync, "PAGE_SIZE", 2)
    monkeypatch.setattr(issue_sync, "MAX_PAGES", 1)
    for i in range(5):
        world.fake.add_issue(str(i))
    for minutes in (0, 1, 2):
        world.run(minutes)
        with world.factory() as db:
            sync = db.get(IssueSync, world.ids["project"])
            if minutes < 2:
                assert sync.since is None and sync.resume["number"] == minutes + 2
            else:
                assert sync.resume is None
                assert sync.since.replace(tzinfo=timezone.utc) == NOW - timedelta(minutes=1)
    with world.factory() as db:
        assert len(list(db.scalars(select(Task.id)))) == 5


def test_replaced_lease_survives_old_worker(world, monkeypatch):
    world.enable()
    replacement = NOW + timedelta(hours=1)
    def replace(sync):
        with world.factory.begin() as db:
            db.get(IssueSync, sync.project_id).lease_until = replacement
        raise ValueError("fixture")
    monkeypatch.setattr(issue_sync.Pass, "run", replace)
    world.run()
    with world.factory() as db:
        state = db.get(IssueSync, world.ids["project"])
        assert state.lease_until.replace(tzinfo=timezone.utc) == replacement
        assert state.last_error is None


def test_inbound_merge_avoids_second_http_get(world, monkeypatch):
    task = world.add_task("Once")
    world.enable()
    world.run()
    world.touch(task)
    monkeypatch.setattr(issue_sync.GiteaIssues, "issue", lambda *args: pytest.fail("duplicate GET"))
    world.run(1)


def test_issue_helper_does_not_import_api_layer():
    import subprocess
    import sys
    subprocess.run([sys.executable, "-B", "-c",
                    "import sys, projectboard.issue_sync, projectboard.reconcile, projectboard.integration_sync, "
                    "projectboard.recurring_worker, projectboard.integration_worker; assert 'fastapi' not in sys.modules"], check=True)


def test_provider_mutations_run_after_database_commit(world):
    from sqlalchemy import event
    active = set()
    engine = world.factory.kw["bind"]
    event.listen(engine, "begin", lambda connection: active.add(connection))
    for action in ("commit", "rollback"):
        event.listen(engine, action, lambda connection: active.discard(connection))
    calls = []

    def observe(request):
        if request.method != "GET":
            assert not active
            calls.append(request.method)
        return False

    world.fake.fail = observe
    world.enable()
    task = world.add_task("Draft")
    world.run()
    with world.factory.begin() as db:
        db.get(Task, task).title = "Edited"
    world.touch(task)
    world.run(1)
    assert "POST" in calls and "PATCH" in calls
    assert link_of(world, task).state == "linked"


def test_candidate_spill_preserves_snapshot_and_closes_on_stop(world, monkeypatch):
    tasks = sorted(world.add_task(str(i)) for i in range(4))
    world.enable()
    sync = issue_sync.Pass(world.factory, None, world.ids["project"], NOW)
    spool = issue_sync.SpooledTemporaryFile
    files = []

    def tiny(**kwargs):
        assert kwargs["max_size"] == 256 * 1024
        files.append(spool(max_size=16, mode=kwargs["mode"]))
        return files[-1]

    monkeypatch.setattr(issue_sync, "SpooledTemporaryFile", tiny)
    pending = sync.changed_tasks(0)
    assert next(pending) == tasks[0]
    assert files[0]._rolled
    world.add_task("After cutoff")
    assert list(pending) == tasks[1:]
    assert files[0].closed
    pending = sync.changed_tasks(0)
    next(pending)
    pending.close()
    assert files[1].closed


def test_checkpoint_survives_timeout_before_outbound(world, monkeypatch):
    world.enable()
    monkeypatch.setattr(issue_sync, "PAGE_SIZE", 2)
    for n in range(3):
        world.fake.add_issue(str(n))
    with monkeypatch.context() as patch:
        patch.setattr(issue_sync.Pass, "comments", lambda self: (_ for _ in ()).throw(TimeoutError()))
        world.run()
    with world.factory() as db:
        state = db.get(IssueSync, world.ids["project"])
        assert state.resume["number"] == 2 and state.cursor is None and state.since is None
    world.run(1)
    with world.factory() as db:
        assert db.get(IssueSync, world.ids["project"]).resume is None
        assert len(list(db.scalars(select(Task.id)))) == 3


def test_recovery_search_cannot_treat_truncation_as_absence(monkeypatch):
    client = object.__new__(issue_sync.GiteaIssues)
    monkeypatch.setattr(issue_sync, "PAGE_SIZE", 1)
    monkeypatch.setattr(issue_sync, "MAX_PAGES", 2)
    client.call = lambda *a, params: [{"id": params["page"]}]
    rows = client.comments("owner/repo", 1)
    assert [next(rows)["id"], next(rows)["id"]] == [1, 2]
    with pytest.raises(ValueError, match="Incomplete"):
        next(rows)
    with pytest.raises(ValueError, match="Incomplete"):
        client.labels("owner/repo")


def test_comment_recovery_groups_ambiguous_posts(world, monkeypatch):
    task = world.add_task("Thread")
    world.enable()
    world.run()
    with world.factory.begin() as db:
        rows = [TaskComment(task_id=task, author_kind="member", body=str(n),
                            issue_state="posting", created_at=NOW) for n in range(3)]
        db.add_all(rows)
        db.flush()
        markers = [issue_sync.COMMENT_MARKER.format(row.id) for row in rows]
    calls = []
    def lookup(self, repo, number):
        calls.append(number)
        # Somebody else quoting a marker does not make it our comment.
        return [{"body": markers[0], "id": 9, "user": {"login": "someone"}},
                *({"body": marker, "id": n + 1, "user": {"login": "bot"}} for n, marker in enumerate(markers))]
    monkeypatch.setattr(issue_sync.GiteaIssues, "comments", lookup)
    monkeypatch.setattr(issue_sync.GiteaIssues, "comment", lambda *args: pytest.fail("duplicate"))
    world.run(1)
    assert calls == [1]
    with world.factory() as db:
        assert set(db.scalars(select(TaskComment.issue_comment_id))) == {1, 2, 3}


def test_unchanged_comments_skip_replay_but_keep_edits(world):
    task = world.add_task("Thread")
    world.enable()
    world.run()
    number = link_of(world, task).issue_number
    sync = issue_sync.Pass(world.factory, None, world.ids["project"], NOW)
    comment = world.fake.make_comment(number, "original", "member")
    sync.inbound_comment(comment)
    assert sync.unchanged_comments([comment]) == {(comment["id"], number): "original"}
    updated = dict(comment, body="edited")
    sync.read_pages(lambda *_: [updated], sync.inbound_comment, "id")
    with world.factory() as db:
        assert db.scalar(select(TaskComment.body)) == "edited"


def test_missing_issue_is_deferred_but_new_edits_and_recovery_win(world):
    task = world.add_task("Missing")
    world.enable()
    world.run()
    number = link_of(world, task).issue_number
    original = world.fake.issues.pop(number)
    world.touch(task)
    world.run(1)
    first = link_of(world, task)
    assert first.state == "error" and first.retry_after is not None
    world.run(2)
    assert link_of(world, task).retry_after == first.retry_after
    world.touch(task)
    world.run(3)
    second = link_of(world, task).retry_after
    assert second > first.retry_after
    world.run(18)
    assert link_of(world, task).retry_after > second
    world.fake.issues[number] = original
    world.run(19)
    recovered = link_of(world, task)
    assert recovered.state == "linked" and recovered.retry_after is None


def test_checklist_merge_reuses_one_projection_and_preserves_task_scope(world):
    from sqlalchemy import event
    task = world.add_task("Target", checklist=["One", "Two", "Three"])
    other = world.add_task("Other", checklist=["Untouched"])
    world.enable()
    world.run()
    original = world.fake.issues[link_of(world, task).issue_number]
    original["body"] = render_body("", [["First", True], ["Second", False]], task, "PB-0001")
    sync = issue_sync.Pass(world.factory, None, world.ids["project"], NOW)
    sync.labels = {}
    reads = []
    engine = world.factory.kw["bind"]
    def record(conn, cur, statement, *args):
        if statement.startswith("SELECT") and "FROM checklist_item" in statement:
            reads.append(statement)
    event.listen(engine, "before_cursor_execute", record)
    try:
        sync.inbound(original)
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert len(reads) == 1
    with world.factory() as db:
        assert [(i.title, i.done) for i in issue_sync.checklist_rows(db, task)] == [
            ("First", True), ("Second", False)]
        assert [i.title for i in issue_sync.checklist_rows(db, other)] == ["Untouched"]


def test_comment_marker_search_preserves_multiple_matches_and_ignores_noise():
    marker = issue_sync.COMMENT_MARKER.format("12345678-1234-1234-1234-123456789abc")
    body = f"🌱 <!-- projectboard:comment incomplete --> {marker} x {marker}"
    assert issue_sync.COMMENT_TAG.findall(body) == [marker, marker]


def test_cancelling_an_issue_asks_a_person(world):
    task_id = world.add_task("Drop it", "ready")
    world.enable()
    world.run()
    number = link_of(world, task_id).issue_number
    world.fake.issues[number]["labels"] = [world.fake.label("status/cancelled")]
    world.run(1)
    with world.factory() as db:
        assert db.get(Task, task_id).status == "verification"
    assert world.fake.status(number) == ["status/verification"]


@pytest.mark.parametrize("state", ["queued", "failed"])
def test_gitea_cannot_step_around_an_execution(world, state):
    from uuid import uuid4
    from projectboard.agent_models import Agent
    from projectboard.execution_models import HermesExecution
    task_id = world.add_task("Build", "in_progress")
    world.enable()
    world.run()
    with world.factory() as db, db.begin():
        project = db.get(Project, world.ids["project"])
        agent = Agent(workspace_id=project.workspace_id, subject="hermes:svc", permission="claim")
        db.add(agent)
        db.flush()
        db.add(HermesExecution(id=uuid4(), project_id=project.id, task_id=task_id, repository_id=world.ids["repository"],
                               requester_id=agent.id, spec={}, claim_snapshot="", scope_digest="", state=state, lane="standard",
                               attempts=0, lost_leases=0, created_at=NOW, updated_at=NOW))
    number = link_of(world, task_id).issue_number
    world.fake.issues[number]["state"] = "closed"
    world.run(1)
    with world.factory() as db:
        assert db.get(Task, task_id).status == "in_progress"
    # The issue follows the task: open again, with the status that still holds.
    assert world.fake.issues[number]["state"] == "open"
    assert world.fake.status(number) == ["status/in_progress"]


def test_a_marker_counts_only_from_the_bot(world):
    task_id = world.add_task("Mine", "done")
    fake = world.fake.add_issue("Taken over", render_body("Do something else", [], task_id, "PB-0001"))
    world.enable()
    world.run()
    with world.factory() as db:
        task = db.get(Task, task_id)
        assert task.title == "Mine" and task.status == "done" and db.get(TaskIssueLink, task_id) is None
        # It is an ordinary issue by someone else, so it arrives as one.
        imported = db.scalars(select(Task).where(Task.title == "Taken over")).one()
    assert f"projectboard:task {imported.id}" in fake["body"]
    # A typed comment marker does not hide the comment.
    world.fake.comments[fake["number"]] = [world.fake.make_comment(
        fake["number"], "<!-- projectboard:comment 12345678-1234-1234-1234-123456789abc --> Read me", "mallory")]
    world.run(1)
    with world.factory() as db:
        assert db.scalars(select(TaskComment.author_name)).all() == ["mallory"]


def test_an_unknown_bot_never_adopts_or_duplicates(world, monkeypatch):
    task_id = world.add_task("Recover")
    world.enable()
    with world.factory() as db, db.begin():
        db.add(TaskIssueLink(task_id=task_id, repository_id=world.ids["repository"], state="creating"))
    world.fake.add_issue("Recover", render_body("", [], task_id, "PB-0001"), login="bot")
    world.fake.knows_itself = False
    world.run()
    assert len(world.fake.issues) == 1 and link_of(world, task_id).issue_number is None
    monkeypatch.setenv("GITEA_ISSUE_BOT", "Bot")
    client = world.fake.client(monkeypatch)
    with world.factory() as db, db.begin():
        db.get(IssueSync, world.ids["project"]).sync_after = None
    issue_sync.sync_once(now=NOW + timedelta(minutes=1), gitea=client, factory=world.factory)
    assert len(world.fake.issues) == 1 and link_of(world, task_id).issue_number == 1


def test_checklist_lines_keep_their_row_and_their_order(world):
    task_id = world.add_task("Order", checklist=["One", "Two", "Three", "Four"])

    def rows():
        with world.factory() as db:
            return issue_sync.checklist_rows(db, task_id)

    def apply(lines):
        with world.factory() as db, db.begin():
            issue_sync.apply_checklist(db, task_id, lines, issue_sync.checklist_rows(db, task_id))
        assert [[row.title, row.done] for row in rows()] == lines
        return {row.title: row.id for row in rows()}

    first = {row.title: row.id for row in rows()}
    assert list(first) == ["One", "Two", "Three", "Four"]  # as entered, not by random id
    # "One" is removed and "Three" ticked: the others keep their own row instead of moving up one.
    second = apply([["Two", False], ["Three", True], ["Four", False]])
    assert second == {title: first[title] for title in ("Two", "Three", "Four")}
    # Moved, renamed in place, and one put in between.
    third = apply([["Four", False], ["Two", False], ["New", False], ["Three", True]])
    assert all(third[title] == first[title] for title in ("Two", "Three", "Four")) and third["New"] not in first.values()
    fourth = apply([["Four", False], ["Second", False], ["New", True], ["Three", True], ["Last", False]])
    assert fourth["Second"] == third["Two"] and fourth["New"] == third["New"]
    # The same title twice stays two rows.
    apply([["Last", False], ["Last", True]])
