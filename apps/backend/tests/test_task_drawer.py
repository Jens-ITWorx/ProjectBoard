"""PB-1102: the drawer explains up front why a task cannot be started or finished."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from projectboard.main import app
from projectboard.auth import identity
from projectboard.database import Base
from projectboard.models import Workspace, Membership
from projectboard import core, detail_routes, planning_routes, task_table, verification_routes, workspaces


@pytest.fixture
def client(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    for module in (core, detail_routes, planning_routes, task_table, verification_routes, workspaces):
        monkeypatch.setattr(module, "session_factory", lambda: factory)
    with factory() as db, db.begin():
        w = Workspace(name="Test")
        db.add(w)
        db.flush()
        wid = str(w.id)
        db.add(Membership(workspace_id=w.id, subject="alice", role="owner"))
    app.dependency_overrides[identity] = lambda: "alice"
    c = TestClient(app)
    pid = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Web", "key": "WEB"}).json()["id"]
    try:
        yield c, f"/api/v1/projects/{pid}/tasks"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_readiness_lists_every_reason_and_matches_the_gate(client):
    c, base = client
    task = c.post(base, json={"title": "Launch", "description": "Go **live**"}).json()
    prereq = c.post(base, json={"title": "Legal review"}).json()
    sub = c.post(base, json={"title": "DNS switch"}).json()
    tid = task["id"]
    c.put(f"{base}/{sub['id']}/relations", json={"parent_id": tid})
    c.put(f"{base}/{tid}/relations", json={"blocker": "Waiting for budget", "prerequisites": [prereq["id"]]})
    c.post(f"{base}/{tid}/checklist", json={"title": "Smoke test"})
    c.post(f"/api/v1/projects/{task['project_id']}/tasks/{tid}/criteria", json={"description": "Pages load"})

    d = c.get(f"{base}/{tid}/details").json()
    r = d["readiness"]
    assert r["blocker"] == "Waiting for budget"
    assert [x["key"] for x in r["open_prerequisites"]] == ["WEB-0002"]
    assert r["open_prerequisites"][0]["status"] == "backlog"
    assert r["unverified_criteria"] == 1 and r["open_checklist"] == 1
    assert [x["key"] for x in r["open_subtasks"]] == ["WEB-0003"]
    assert r["can_start"] is False and r["can_finish"] is False
    assert [x["title"] for x in d["prerequisite_tasks"]] == ["Legal review"]
    assert d["subtasks"][0]["key"] == "WEB-0003" and d["parent"] is None
    assert c.get(f"{base}/{sub['id']}/details").json()["parent"]["key"] == "WEB-0001"
    # The gate reports the first reason the readiness lists.
    assert c.put(f"{base}/{tid}", json={**task, "status": "done"}).json()["detail"] == "Task has an unresolved blocker"

    c.put(f"{base}/{tid}/relations", json={"blocker": None, "prerequisites": [prereq["id"]]})
    c.put(f"{base}/{prereq['id']}", json={**prereq, "status": "done"})
    r = c.get(f"{base}/{tid}/details").json()["readiness"]
    assert r["can_start"] is True and r["can_finish"] is False and r["open_prerequisites"] == []
    assert c.put(f"{base}/{tid}", json={**task, "status": "in_progress"}).status_code == 200
    assert c.put(f"{base}/{tid}", json={**task, "status": "done"}).json()["detail"] == "Required acceptance criteria not verified"


def test_title_and_description_are_editable(client):
    c, base = client
    task = c.post(base, json={"title": "Draft"}).json()
    changed = c.put(f"{base}/{task['id']}", json={**task, "title": "Final copy", "description": "## Scope\n- Home"}).json()
    assert changed["title"] == "Final copy" and changed["description"] == "## Scope\n- Home"
    assert c.put(f"{base}/{task['id']}", json={**task, "title": ""}).status_code == 422
