from datetime import date
from uuid import UUID, uuid4

from test_core_api import client  # noqa: F401
from projectboard import core, recurrence, workspace_tools
from projectboard.context_changes import ContextChange
from projectboard.models import Membership
from projectboard.planning_models import TaskPlan
from projectboard.task_details import ChecklistItem
from projectboard.ux_models import NotificationRead


def test_repeating_task(client, monkeypatch):
    c, wid = client
    monkeypatch.setattr(recurrence, "session_factory", core.session_factory)
    monkeypatch.setattr(recurrence.clock, "today", lambda: date(2026, 12, 12))
    pid = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name":"Test"}).json()["id"]
    base = f"/api/v1/projects/{pid}/tasks"
    task = c.post(base, json={"title":"Monthly","due_date":"2027-01-31"}).json()
    path = base + "/" + task["id"]
    assert c.get(path + "/repeat").json()["frequency"] is None
    assert c.put(path + "/repeat", json={"frequency":"monthly"}).status_code == 200
    with core.session_factory()() as db, db.begin():
        db.add(ChecklistItem(task_id=UUID(task["id"]), title="Check", done=True))
    for status in ("done", "backlog", "done"):
        assert c.put(path, json={"status":status,"title":"Monthly"}).status_code == 200
    next_id = c.get(path + "/repeat").json()["successor"]
    assert next_id and len(c.get(base).json()) == 2
    second = base + "/" + next_id
    assert c.get(second + "/repeat").json()["frequency"] == "monthly"
    assert c.get(second + "/details").json()["checklist"][0]["done"] is False
    assert c.put(second, json={"status":"done","title":"Monthly"}).status_code == 409
    with core.session_factory()() as db:
        plan = db.get(TaskPlan, UUID(next_id))
        assert plan.due_date == date(2027,2,28) and plan.assignee == "alice"
    assert recurrence.next_due(date(2027,2,28), "monthly", 31) == date(2027,3,31)
    assert c.put(second + "/repeat", json={"frequency":None}).status_code == 200
    with core.session_factory()() as db, db.begin():
        db.query(Membership).filter_by(workspace_id=UUID(wid), subject="alice").one().role = "viewer"
    assert c.put(second + "/repeat", json={"frequency":"weekly"}).status_code == 403


def test_cross_project_activity_and_shortcuts(client, monkeypatch):
    c, wid = client
    monkeypatch.setattr(workspace_tools,"session_factory",core.session_factory)
    base = f"/api/v1/workspaces/{wid}"
    for i, key in enumerate(("AA","BB"),1):
        p = c.post(base + "/projects", json={"name":key,"key":key}).json()
        task = c.post(f"/api/v1/projects/{p['id']}/tasks",json={"title":key}).json()
        with core.session_factory()() as db, db.begin():
            for n, actor in enumerate(("alice","bob")):
                db.add(ContextChange(seq=i*2+n,project_id=UUID(p["id"]),actor=actor,entity="task",
                                     operation="INSERT",record={**task,"number":1}))
    feed = c.get(base + "/notifications").json()["events"]
    assert [e["task"]["key"] for e in feed] == ["BB-0001","AA-0001"]
    with core.session_factory()() as db, db.begin():
        db.add(NotificationRead(project_id=UUID(p["id"]),subject="alice",seq=5))
    assert len(c.get(base + "/notifications").json()["events"]) == 1
    url = "/shortcuts?ids=" + task["id"]
    assert c.get(base+url).json()[0]["key"] == "BB-0001"
    assert c.get(f"/api/v1/workspaces/{uuid4()}"+url).status_code == 403
