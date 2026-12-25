from test_core_api import client
from projectboard import agent_routes, auth, core, planning_routes, ux_routes
from projectboard.main import app


def test_restricted_worker(client, monkeypatch):
    monkeypatch.setenv("HERMES_TYPED_HANDOFF_REQUIRED", "false")  # the older protocol, still available when switched off
    c, wid = client
    for module in (agent_routes, planning_routes):
        monkeypatch.setattr(module, "session_factory", core.session_factory)
    for name in ("ISSUER", "JWKS_URL", "AUDIENCE"):
        monkeypatch.setenv("OIDC_" + name, "app")
    monkeypatch.setenv("OIDC_DELEGATED_CLIENTS", '{"client":"hermes"}')
    monkeypatch.setattr(auth.jwt, "decode", lambda *args, **kwargs: {})
    monkeypatch.setattr(auth, "verify", lambda *args: {"sub": "svc", "aud": "client"})
    c.headers["Authorization"] = "Bearer fixture"
    ws = f"/api/v1/workspaces/{wid}"
    pid, hidden = [c.post(ws+"/projects", json={"name": key, "key": key}).json()["id"] for key in ("WORK", "OTHER")]
    base = "/api/v1/projects/" + pid
    subject = "hermes:svc"
    grant = {"subject": subject, "permission": "claim", "task_mode": "labeled"}
    assert c.put(ws+"/agents", json=grant).status_code == 422
    assert c.put(ws+"/agents", json={**grant, "project_ids": [pid]}).json()["task_mode"] == "labeled"
    def task(title, label=False, owner=None):
        row = c.post(base+"/tasks", json={"title": title}).json()
        path = base + "/tasks/" + row["id"]
        if owner:
            assert c.put(path+"/plan", json={"assignee": owner}).status_code == 200
        assert c.put(path+"/hermes-auto", json={"enabled": label}).json()["assigned_to_hermes"] == (owner == subject)
        return path
    free = task("Labeled", True)
    direct = task("Direct", owner=subject)
    other = task("Taken", True, "alice")
    plain = task("No label")
    app.dependency_overrides.clear()
    assert c.get("/api/v1/me").json()["subject"] == subject
    assert [row["id"] for row in c.get(ws+"/projects").json()] == [pid]
    assert c.get("/api/v1/projects/"+hidden+"/agent-ready-tasks").status_code == 403
    assert {row["title"] for row in c.get(base+"/agent-ready-tasks").json()["tasks"]} == {"Direct", "Labeled"}
    assert c.get(base+"/tasks").status_code == 403
    for path in (other, plain):
        assert c.get(path+"/agent-work-pack").status_code == 409
        assert c.post(path+"/lease/claim", json={}).status_code == 409
    assert c.get(direct+"/agent-work-pack").status_code == 200
    assert c.put(plain+"/hermes-auto", json={"enabled": True}).status_code == 403
    def claim(path):
        return {"token": c.post(path+"/lease/claim", json={}).json()["token"], "note": "Result"}
    body = claim(free)
    assert c.post(free+"/lease/heartbeat", json=body).status_code == 200
    assert c.put(free, headers={"X-Task-Lease":body["token"]}, json={"title":"Test","status":"done"}).status_code == 403
    assert c.patch(free+"/agent-status", headers={"X-Task-Lease":body["token"]}, json={"status":"verification"}).status_code == 403
    app.dependency_overrides[auth.identity] = lambda: "alice"
    assert c.put(free+"/plan", json={"assignee":"alice"}).status_code == 200
    app.dependency_overrides.clear()
    for action in ("heartbeat", "handoff"):
        assert c.post(free+"/lease/"+action, json=body).status_code == 409
    app.dependency_overrides[auth.identity] = lambda: "alice"
    assert c.put(free, json={"title":"Edited","status":"backlog"}).status_code == 409
    assert c.put(free+"/plan", json={"assignee":None,"due_date":"2027-01-01"}).status_code == 200
    app.dependency_overrides.clear()
    assert c.post(free+"/lease/handoff", json=body).status_code == 409
    body = claim(direct)
    assert c.post(direct+"/lease/handoff", json={**body,"note":" "}).status_code == 422
    assert c.post(direct+"/lease/handoff", json=body).json() == {"released": True}
    assert c.post(direct+"/lease/handoff", json=body).status_code == 409
    app.dependency_overrides[auth.identity] = lambda: "alice"
    from projectboard.issue_models import TaskComment
    from sqlalchemy import select
    with core.session_factory()() as db:
        comment = db.scalars(select(TaskComment)).one()
        assert (comment.body, comment.author, comment.issue_state) == ("Result", subject, None)
    assert c.get(direct).json()["status"] == "verification"
    # The claim moved the card to In progress; unassigned again, it no longer belongs to Hermes.
    assert c.get(free).json()["status"] == "in_progress"


def worker(client, monkeypatch):
    c, wid = client
    for module in (agent_routes, planning_routes, ux_routes):
        monkeypatch.setattr(module, "session_factory", core.session_factory)
    for name in ("ISSUER", "JWKS_URL", "AUDIENCE"):
        monkeypatch.setenv("OIDC_" + name, "app")
    monkeypatch.setenv("OIDC_DELEGATED_CLIENTS", '{"client":"hermes"}')
    monkeypatch.setattr(auth.jwt, "decode", lambda *args, **kwargs: {})
    monkeypatch.setattr(auth, "verify", lambda *args: {"sub": "svc", "aud": "client"})
    c.headers["Authorization"] = "Bearer fixture"
    ws = f"/api/v1/workspaces/{wid}"
    pid = c.post(ws+"/projects", json={"name": "Flow", "key": "FLOW"}).json()["id"]
    return c, ws, pid


def as_human(name="alice"):
    app.dependency_overrides[auth.identity] = lambda: name


def test_default_mode_takes_board_work_in_order_and_moves_cards(client, monkeypatch):
    monkeypatch.setenv("HERMES_TYPED_HANDOFF_REQUIRED", "false")  # the older protocol, still available when switched off
    c, ws, pid = worker(client, monkeypatch)
    base = "/api/v1/projects/" + pid
    subject = "hermes:svc"
    registered = c.put(ws+"/agents", json={"subject": subject, "permission": "claim", "project_ids": [pid]}).json()
    assert registered["task_mode"] == "all"
    assert [a["task_mode"] for a in c.get(ws+"/agents").json()] == ["all"]

    def task(title, status="ready", owner=None):
        row = c.post(base+"/tasks", json={"title": title, "status": status}).json()
        if owner:
            assert c.put(base+"/tasks/"+row["id"]+"/plan", json={"assignee": owner}).status_code == 200
        return row["id"]
    first, second = task("First"), task("Second")
    later = task("Later", "backlog")
    theirs = task("Theirs", owner="alice")
    inbox = task("Inbox", "inbox")
    # Humans order the Ready column on the board; Hermes follows that order, not creation order.
    assert c.put(base+"/tasks/"+second+"/board-position", json={"before": first}).status_code == 200
    label = c.get(base+"/tasks/"+first+"/hermes-auto").json()
    assert (label["hermes_mode"], label["enabled"]) == ("all", False)

    app.dependency_overrides.clear()
    queue = [row["id"] for row in c.get(base+"/agent-ready-tasks").json()["tasks"]]
    assert queue == [second, first, later]
    assert theirs not in queue and inbox not in queue
    top = second
    lease = c.post(base+"/tasks/"+top+"/lease/claim", json={}).json()
    assert c.get(base+"/tasks/"+top+"/agent-work-pack").status_code == 200
    as_human()
    card = c.get(base+"/tasks/"+top).json()
    assert card["status"] == "in_progress"
    assert c.get(base+"/tasks/"+top+"/plan").json()["assignee"] == subject
    app.dependency_overrides.clear()
    assert top not in [row["id"] for row in c.get(base+"/agent-ready-tasks").json()["tasks"]]
    body = {"token": lease["token"], "note": "Done, see PR"}
    assert c.post(base+"/tasks/"+top+"/lease/heartbeat", json=body).status_code == 200
    assert c.post(base+"/tasks/"+top+"/lease/handoff", json=body).json() == {"released": True}
    as_human()
    assert c.get(base+"/tasks/"+top).json()["status"] == "verification"

    # Labeled mode keeps only cards assigned to Hermes or labelled hermes-auto; omitting the mode keeps it.
    as_human()
    assert c.put(ws+"/agents", json={"subject": subject, "permission": "claim", "task_mode": "labeled", "project_ids": [pid]}).json()["task_mode"] == "labeled"
    assert c.put(ws+"/agents", json={"subject": subject, "permission": "claim", "project_ids": [pid]}).json()["task_mode"] == "labeled"
    assert c.put(base+"/tasks/"+later+"/hermes-auto", json={"enabled": True}).json()["hermes_mode"] == "labeled"
    assert c.put(ws+"/agents", json={"subject": subject, "permission": "claim", "task_mode": "some", "project_ids": [pid]}).status_code == 422
    app.dependency_overrides.clear()
    assert [row["id"] for row in c.get(base+"/agent-ready-tasks").json()["tasks"]] == [later]
    assert c.post(base+"/tasks/"+first+"/lease/claim", json={}).status_code == 409


def test_lapsed_lease_resumes_own_in_progress_card_first(client, monkeypatch):
    monkeypatch.setenv("HERMES_TYPED_HANDOFF_REQUIRED", "false")  # the older protocol, still available when switched off
    c, ws, pid = worker(client, monkeypatch)
    base = "/api/v1/projects/" + pid
    assert c.put(ws+"/agents", json={"subject": "hermes:svc", "permission": "claim", "project_ids": [pid]}).status_code == 200
    started = c.post(base+"/tasks", json={"title": "Started", "status": "ready"}).json()["id"]
    waiting = c.post(base+"/tasks", json={"title": "Waiting", "status": "ready"}).json()["id"]
    app.dependency_overrides.clear()
    old = c.post(base+"/tasks/"+started+"/lease/claim", json={"seconds": 30}).json()
    from datetime import datetime, timedelta, timezone
    from uuid import UUID
    from projectboard.agent_models import Lease
    with core.session_factory()() as db, db.begin():
        db.get(Lease, UUID(started)).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    assert [row["id"] for row in c.get(base+"/agent-ready-tasks").json()["tasks"]] == [started, waiting]
    stale = {"token": old["token"], "note": "Late"}
    assert c.post(base+"/tasks/"+started+"/lease/handoff", json=stale).status_code == 409
    fresh = c.post(base+"/tasks/"+started+"/lease/claim", json={}).json()
    assert c.post(base+"/tasks/"+started+"/lease/handoff", json={"token": fresh["token"], "note": "Finished"}).status_code == 200
