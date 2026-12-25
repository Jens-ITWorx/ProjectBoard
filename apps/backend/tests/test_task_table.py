import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from projectboard.main import app
from projectboard.auth import identity
from projectboard.database import Base
from projectboard.models import Workspace, Membership
from projectboard import core, detail_routes, planning_routes, task_table, workspaces


@pytest.fixture
def client(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    for module in (core, detail_routes, planning_routes, task_table, workspaces):
        monkeypatch.setattr(module, "session_factory", lambda: factory)
    with factory() as db, db.begin():
        w = Workspace(name="Test")
        db.add(w)
        db.flush()
        wid = str(w.id)
        db.add(Membership(workspace_id=w.id, subject="alice", role="owner"))
        db.add(Membership(workspace_id=w.id, subject="bob", role="member"))
    app.dependency_overrides[identity] = lambda: "alice"
    c = TestClient(app)
    pid = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Web", "key": "WEB"}).json()["id"]
    try:
        yield c, pid
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def make(c, pid, title, priority="normal"):
    return c.post(f"/api/v1/projects/{pid}/tasks", json={"title": title, "priority": priority}).json()


def test_filters_sorting_paging_and_progress(client):
    c, pid = client
    base = f"/api/v1/projects/{pid}"
    a = make(c, pid, "Homepage design", "high")
    b = make(c, pid, "Migrate content", "critical")
    make(c, pid, "Redirects", "low")
    c.put(f"{base}/tasks/{b['id']}/plan", json={"assignee": "bob", "due_date": "2026-12-20"})
    item = c.post(f"{base}/tasks/{a['id']}/checklist", json={"title": "Wireframes"}).json()
    c.post(f"{base}/tasks/{a['id']}/checklist", json={"title": "Review"})
    c.put(f"{base}/tasks/{a['id']}/checklist/{item['id']}", json={"title": "Wireframes", "done": True})

    table = c.get(f"{base}/task-table").json()
    assert table["total"] == 3 and table["active"] == 3 and table["done"] == 0
    assert [t["key"] for t in table["tasks"]] == ["WEB-0001", "WEB-0002", "WEB-0003"]
    first = table["tasks"][0]
    assert (first["checklist_done"], first["checklist_total"]) == (1, 2)
    assert table["tasks"][1]["assignee"] == "bob" and table["tasks"][1]["due_date"] == "2026-12-20"

    by_priority = c.get(f"{base}/task-table?sort=priority").json()["tasks"]
    assert [t["priority"] for t in by_priority] == ["critical", "high", "low"]
    by_due = c.get(f"{base}/task-table?sort=due_date&direction=desc").json()["tasks"]
    assert by_due[0]["key"] == "WEB-0002"  # tasks without a deadline stay last
    assert c.get(f"{base}/task-table?q=migr").json()["total"] == 1
    assert [t["key"] for t in c.get(f"{base}/task-table?q=web-3").json()["tasks"]] == ["WEB-0003"]
    assert c.get(f"{base}/task-table?assignee=bob").json()["total"] == 1
    assert c.get(f"{base}/task-table?unassigned=true").json()["total"] == 2
    assert c.get(f"{base}/task-table?priority=low").json()["total"] == 1
    page = c.get(f"{base}/task-table?limit=2&offset=2").json()
    assert page["total"] == 3 and [t["key"] for t in page["tasks"]] == ["WEB-0003"]
    assert c.get(f"{base}/task-table?sort=nope").status_code == 422


def test_bulk_change_is_one_action_and_all_or_nothing(client):
    c, pid = client
    base = f"/api/v1/projects/{pid}"
    ids = [make(c, pid, f"Task {n}")["id"] for n in range(20)]
    result = c.post(f"{base}/tasks/bulk", json={"task_ids": ids, "status": "ready", "priority": "high", "assignee": "bob", "set_assignee": True})
    assert result.status_code == 200 and result.json() == {"updated": 20}
    rows = c.get(f"{base}/task-table?limit=50").json()["tasks"]
    assert {(t["status"], t["priority"], t["assignee"]) for t in rows} == {("ready", "high", "bob")}

    cleared = c.post(f"{base}/tasks/bulk", json={"task_ids": ids[:2], "assignee": None, "set_assignee": True})
    assert cleared.status_code == 200
    assert c.get(f"{base}/task-table?unassigned=true").json()["total"] == 2

    dates = {"task_ids":ids, "set_due_date":True, "due_date":"2027-01-03"}
    assert c.post(f"{base}/tasks/bulk", json=dates).status_code == 200
    stale = {**dates, "due_date":None, "expected":{i:{"due_date":None} for i in ids}}
    assert c.post(f"{base}/tasks/bulk", json=stale).status_code == 409
    assert {r["due_date"] for r in c.get(f"{base}/task-table?limit=50").json()["tasks"]} == {"2027-01-03"}
    assert c.post(f"{base}/tasks/bulk", json={**dates, "due_date":None}).status_code == 200
    assert c.get(f"{base}/task-table?unassigned=true").json()["total"] == 2

    # A blocked task aborts the whole change and is named in the error.
    c.put(f"{base}/tasks/{ids[5]}/relations", json={"blocker": "Waiting for legal"})
    c.post(f"{base}/tasks/bulk", json={"task_ids": ids[:5], "status": "backlog"})
    failed = c.post(f"{base}/tasks/bulk", json={"task_ids": ids[:6], "status": "in_progress"})
    assert failed.status_code == 409
    assert failed.json()["detail"] == {"detail": "Task has an unresolved blocker", "task": "WEB-0006"}
    assert c.get(f"{base}/task-table?status=backlog").json()["total"] == 5  # nothing changed

    assert c.post(f"{base}/tasks/bulk", json={"task_ids": ids[:1]}).status_code == 422
    assert c.post(f"{base}/tasks/bulk", json={"task_ids": ids[:1], "assignee": "mallory", "set_assignee": True}).status_code == 403
    other = c.post(f"/api/v1/projects/{pid}/tasks/bulk", json={"task_ids": ["00000000-0000-0000-0000-000000000000"], "priority": "low"})
    assert other.status_code == 404


def test_bulk_requires_write_access(client):
    c, pid = client
    t = make(c, pid, "One")
    app.dependency_overrides[identity] = lambda: "mallory"
    assert c.post(f"/api/v1/projects/{pid}/tasks/bulk", json={"task_ids": [t["id"]], "priority": "low"}).status_code == 403
    assert c.get(f"/api/v1/projects/{pid}/task-table").status_code == 403


def test_search_treats_like_wildcards_as_text(client):
    c, pid = client
    base = f"/api/v1/projects/{pid}"
    make(c, pid, "Raise limit to 100%", "normal")
    make(c, pid, "Rename user_id column", "normal")
    make(c, pid, "Plain task", "normal")
    assert [t["title"] for t in c.get(f"{base}/task-table", params={"q": "%"}).json()["tasks"]] == ["Raise limit to 100%"]
    assert [t["title"] for t in c.get(f"{base}/task-table", params={"q": "_"}).json()["tasks"]] == ["Rename user_id column"]


def test_open_filter_hides_done_and_cancelled(client):
    """PB-1413: the list shows open work by default; done and cancelled are counted for the toggle."""
    c, pid = client
    base = f"/api/v1/projects/{pid}"
    keep = make(c, pid, "Open work")
    for title, status in (("Shipped", "done"), ("Dropped", "cancelled")):
        t = make(c, pid, title)
        assert c.put(f"{base}/tasks/{t['id']}", json={**t, "status": status}).status_code == 200
    open_only = c.get(f"{base}/task-table?open=true").json()
    assert [t["id"] for t in open_only["tasks"]] == [keep["id"]] and open_only["total"] == 1
    assert open_only["closed"] == 2
    assert c.get(f"{base}/task-table").json()["total"] == 3
    # An explicit status filter wins over open.
    assert [t["title"] for t in c.get(f"{base}/task-table?open=true&status=done").json()["tasks"]] == ["Shipped"]
