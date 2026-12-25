"""PB-1104: the overview counts only real tasks, and each count matches its list and its filtered view."""
from datetime import date, timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from projectboard.main import app
from projectboard.auth import identity
from projectboard.database import Base
from projectboard.models import Workspace, Membership
from projectboard import core, dashboard, detail_routes, planning_routes, task_table, workspaces


@pytest.fixture
def client(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    for module in (core, dashboard, detail_routes, planning_routes, task_table, workspaces):
        monkeypatch.setattr(module, "session_factory", lambda: factory)
    with factory() as db, db.begin():
        w = Workspace(name="Test")
        db.add(w)
        db.flush()
        wid = str(w.id)
        db.add(Membership(workspace_id=w.id, subject="alice", role="owner"))
        db.add(Membership(workspace_id=w.id, subject="bob", role="member"))
    app.dependency_overrides[identity] = lambda: "alice"
    try:
        yield TestClient(app), wid
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_dashboard_counts_lists_and_portfolio(client):
    c, wid = client
    w = f"/api/v1/workspaces/{wid}"
    p = c.post(w + "/projects", json={"name": "Web", "key": "WEB"}).json()
    base = f"/api/v1/projects/{p['id']}/tasks"
    mk = lambda title, priority="normal": c.post(base, json={"title": title, "priority": priority}).json()
    plan = lambda t, **kw: c.put(f"{base}/{t['id']}/plan", json={"assignee": None, "due_date": None, "milestone_id": None, **kw})
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    # PB-1411: Focus is work in progress, due, critical or ready-and-high; "Urgent fix" is in progress.
    urgent = mk("Urgent fix", "high"); plan(urgent, assignee="alice"); c.put(f"{base}/{urgent['id']}", json={**urgent, "status": "in_progress"})
    mk("High but not now", "high")
    late = mk("Late copy"); plan(late, assignee="alice", due_date=yesterday)
    mk("Someone else's", "critical")
    legal = mk("Legal review")
    launch = mk("Launch")
    c.put(f"{base}/{launch['id']}/relations", json={"prerequisites": [legal["id"]]})
    budget = mk("Budget"); c.put(f"{base}/{budget['id']}/relations", json={"blocker": "Waiting for finance"})
    review = mk("Review me"); c.put(f"{base}/{review['id']}", json={**review, "status": "verification"})
    shipped = mk("Shipped"); c.put(f"{base}/{shipped['id']}", json={**shipped, "status": "done"})
    archived = c.post(w + "/projects", json={"name": "Old", "key": "OLD"}).json()
    c.post(f"/api/v1/projects/{archived['id']}/tasks", json={"title": "Hidden"})
    c.put(f"/api/v1/projects/{archived['id']}", json={"name": "Old", "description": "", "status": "archived"})

    d = c.get(w + "/dashboard").json()
    assert d["counts"] == {"open": 8, "focus": 2, "blocked": 2, "overdue": 1, "review": 1, "done": 1}
    assert [x["title"] for x in d["focus"]] == ["Late copy", "Urgent fix"]
    blocked = {x["title"]: x for x in d["blocked"]}
    assert blocked["Budget"]["reason"] == "Waiting for finance"
    assert blocked["Launch"]["waiting_on"] == ["WEB-0005"] and blocked["Launch"]["reason"] is None
    assert [x["key"] for x in d["overdue"]] == ["WEB-0003"]
    # PB-1411: overlap between panels is named on each row.
    assert {x["title"]: x["also"] for x in d["focus"]} == {"Late copy": ["overdue"], "Urgent fix": []}
    assert d["overdue"][0]["also"] == ["focus"]
    assert c.get(w + "/unowned-critical").json() == {"count": 1}
    assert [x["title"] for x in d["review"]] == ["Review me"]
    # PB-1503: the flow band counts every task of the live projects once, per status.
    assert d["flow"] == {"inbox": 0, "backlog": 6, "ready": 0, "in_progress": 1, "verification": 1, "done": 1, "cancelled": 0}
    assert sum(d["flow"].values()) - d["flow"]["done"] - d["flow"]["cancelled"] == d["counts"]["open"]
    assert d["review"][0]["chain"] == {"criteria": 0, "evidenced": 0, "approved": 0}
    assert d["portfolio"] == [{"id": p["id"], "name": "Web", "status": "active", "total": 9, "done": 1, "blocked": 2, "overdue": 1}]
    # The tiles link to filtered views; those views must agree with the counts.
    focus = c.get(w + "/planning", params={"mode": "focus"}).json()["tasks"]
    assert len(focus) == d["counts"]["focus"]
    board = c.get(w + "/planning").json()["tasks"]
    assert sum(x["blocked"] and x["status"] not in ("done", "cancelled") for x in board) == d["counts"]["blocked"]


def test_dashboard_requires_membership(client):
    c, wid = client
    app.dependency_overrides[identity] = lambda: "mallory"
    assert c.get(f"/api/v1/workspaces/{wid}/dashboard").status_code in (403, 404)


def test_dashboard_batches_recent_activity_and_keeps_each_project_key(client):
    from uuid import UUID
    from projectboard.context_changes import ContextChange
    from test_query_counts import count_queries

    c, wid = client
    w = f"/api/v1/workspaces/{wid}"
    factory = core.session_factory()

    def add(key):
        project = c.post(w + "/projects", json={"name": key, "key": key}).json()
        task = c.post(f"/api/v1/projects/{project['id']}/tasks", json={"title": key}).json()
        with factory() as db, db.begin():
            db.add(ContextChange(project_id=UUID(project["id"]), entity="task", operation="INSERT",
                                 actor="alice", record={"id": task["id"], "number": 1, "title": key}))

    def measure():
        return count_queries(factory.kw["bind"], lambda: c.get(w + "/dashboard").raise_for_status())

    add("ONE")
    single = measure()
    add("TWO")
    assert measure() == single
    activity = c.get(w + "/dashboard").json()["activity"]
    assert [(e["project"], e["task"]["key"]) for e in activity] == [("TWO", "TWO-0001"), ("ONE", "ONE-0001")]

def test_imported_completion_and_observed_throughput(client):
    from uuid import UUID
    from projectboard.context_changes import ContextChange
    from projectboard.core_models import Task
    from projectboard.verification_models import Criterion

    c, wid = client
    w = f"/api/v1/workspaces/{wid}"
    p = c.post(w + "/projects", json={"name":"History","key":"HIS"}).json()
    base = f"/api/v1/projects/{p['id']}"
    tid = c.post(base + "/tasks", json={"title":"Older record"}).json()["id"]
    with dashboard.session_factory()() as db, db.begin():
        task = db.get(Task, UUID(tid))
        task.status = "done"
        task.import_key = "HIS-1"
        db.add(Criterion(task_id=task.id, description="Observed result"))
        for index, status in enumerate(["done","done","backlog","done","done"]):
            db.add(ContextChange(project_id=task.project_id, entity="task",
                                 operation="UPDATE" if index else "INSERT",
                                 record={"id":tid, "status":status}))
    assert c.get(w+"/dashboard").json()["historical_done"] == 1
    assert c.get(base+"/tasks/"+tid).json()["historical_done"]
    assert c.get(base+"/task-table").json()["tasks"][0]["historical_done"]
    assert c.get(w+"/planning?compact=true").json()["tasks"][0]["historical_done"]
    report = c.get(w+"/throughput").json()
    assert len(report)==4 and sum(x["completed"] for x in report)==1
    with dashboard.session_factory()() as db, db.begin():
        db.query(Criterion).update({"active":False})
    assert c.get(w+"/dashboard").json()["historical_done"] == 0
