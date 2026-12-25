import pytest
from test_core_api import client
from projectboard import verification_routes,core
from projectboard.main import app
from projectboard.auth import identity
from projectboard.models import Membership
from uuid import UUID

def test_verification_gate(client,monkeypatch):
    c,wid=client
    monkeypatch.setattr(verification_routes,"session_factory",core.session_factory)
    p=c.post(f"/api/v1/workspaces/{wid}/projects",json={"name":"Test","key":"PB"}).json()
    base=f"/api/v1/projects/{p['id']}"
    t=c.post(base+"/tasks",json={"title":"Task"}).json()
    task=base+"/tasks/"+t["id"]
    criterion=c.post(task+"/criteria",json={"description":"Tests pass"}).json()["id"]
    assert c.put(task,json={"title":"Task","status":"done"}).status_code==409
    evidence=c.post(task+"/criteria/"+criterion+"/evidence",json={"kind":"ci","reference":"run 123"}).json()["id"]
    review=task+"/evidence/"+evidence+"/reviews"
    with core.session_factory()() as db,db.begin():
        db.add(Membership(workspace_id=UUID(str(wid)),subject="reviewer",role="admin"))
    assert c.post(review,json={"decision":"approved","note":"Checked"}).status_code==403  # someone else can review
    app.dependency_overrides[identity]=lambda:"reviewer"
    try:
        assert c.post(review,json={"decision":"rejected","note":"Insufficient"}).status_code==201
        assert c.put(task,json={"title":"Task","status":"done"}).status_code==409
        assert c.post(review,json={"decision":"approved","note":"Verified"}).status_code==201
        assert c.get(task+"/verification").json()["passed"]
        assert c.put(task,json={"title":"Task","status":"done"}).status_code==200
        assert c.get(base+"/verification-report").json()["tasks"][0]["passed"]
        assert c.post(review,json={"decision":"rejected","note":"Closed"}).status_code==409
        assert c.get(base+"/release-readiness").json()["ready"]
        assert c.post(task+"/evidence/"+evidence+"/revoke",json={"decision":"rejected","note":"Regression"}).json()["task_status"]=="verification"
        assert not c.get(base+"/release-readiness").json()["ready"]
        active=c.get(task+"/verification").json()["criteria"][0]
        assert active["id"] != criterion and not active["evidence"]
        assert c.post(review,json={"decision":"approved","note":"stale"}).status_code==404
        criterion=active["id"]
        revised=c.post(task+"/criteria/"+criterion+"/revision",json={"description":"New requirement"})
        assert revised.status_code==201
        assert not c.get(task+"/verification").json()["passed"]
    finally:
        app.dependency_overrides[identity]=lambda:"alice"


@pytest.mark.parametrize("route", ["edit", "placement", "position", "bulk", "issue", "cancel"])
def test_reopen_requires_fresh_evidence(client, monkeypatch, route):
    from projectboard import task_table, ux_routes, issue_sync
    from projectboard.core_models import Task
    from projectboard.verification_models import Criterion, Evidence

    for module in (verification_routes, ux_routes, task_table):
        monkeypatch.setattr(module, "session_factory", core.session_factory)
    c, wid = client
    pid = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name":"Test","key":"PB"}).json()["id"]
    tasks = f"/api/v1/projects/{pid}/tasks"
    tid = c.post(tasks, json={"title":"Task"}).json()["id"]
    task = tasks + "/" + tid

    def prove(cid, reference):
        eid = c.post(task + f"/criteria/{cid}/evidence", json={"kind":"test","reference":reference}).json()["id"]
        path = task + f"/evidence/{eid}/reviews"
        assert c.post(path, json={"decision":"approved","note":"Checked"}).status_code == 201
        return eid

    old = c.post(task + "/criteria", json={"description":"Tests pass"}).json()["id"]
    evidence = prove(old, "before")
    assert c.put(task, json={"status":"done"}).status_code == 200
    if route == "issue":
        with core.session_factory()() as db, db.begin():
            t = db.get(Task, UUID(tid))
            local = {"title":t.title, "description":t.description, "checklist":[], "status":"done", "closed":True}
            issue_sync.apply_to_task(db, t, dict(local, status="backlog", closed=False), local, items=[])
    elif route == "bulk":
        assert c.post(tasks + "/bulk", json={"task_ids":[tid],"status":"backlog"}).status_code == 200
    elif route == "placement":
        assert c.put(task + "/board-placement", json={"from_status":"done","status":"backlog"}).status_code == 200
    elif route == "position":
        assert c.put(task + "/board-position", json={"expected_status":"done","status":"backlog","before":None}).status_code == 200
    else:
        if route == "cancel":
            assert c.put(task, json={"status":"cancelled"}).status_code == 200
        assert c.put(task, json={"status":"backlog"}).status_code == 200

    assert c.put(task, json={"status":"done"}).status_code == 409
    active, = c.get(task + "/verification").json()["criteria"]
    assert active["description"] == "Tests pass" and not active["evidence"]
    with core.session_factory()() as db:
        assert db.get(Criterion, UUID(active["id"])).supersedes_id == UUID(old)
        assert not db.get(Criterion, UUID(old)).active
        assert db.get(Evidence, UUID(evidence)).reference == "before"
    prove(active["id"], "after")
    assert c.put(task, json={"status":"done"}).status_code == 200
