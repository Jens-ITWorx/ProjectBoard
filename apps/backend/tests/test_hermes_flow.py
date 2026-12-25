"""PB-2003: a Hermes worker finishes cards end to end: full work pack, progress on its own lease, questions that
park a card, a limit on fruitless attempts, a lease freed by a changed task, rejected results coming back, and one
queue across its projects."""
from datetime import datetime, timedelta, timezone
from uuid import UUID
from test_core_api import client  # noqa: F401  (fixture)
from projectboard import agent_routes, auth, comments, core, planning_routes, ux_routes, verification_routes
from projectboard.main import app

SUBJECT = "hermes:svc"


def setup(client, monkeypatch, keys=("FLOW",)):
    c, wid = client
    for module in (agent_routes, planning_routes, ux_routes, comments, verification_routes):
        monkeypatch.setattr(module, "session_factory", core.session_factory)
    for name in ("ISSUER", "JWKS_URL", "AUDIENCE"):
        monkeypatch.setenv("OIDC_" + name, "app")
    monkeypatch.setenv("OIDC_DELEGATED_CLIENTS", '{"client":"hermes"}')
    monkeypatch.setattr(auth.jwt, "decode", lambda *args, **kwargs: {})
    monkeypatch.setattr(auth, "verify", lambda *args: {"sub": "svc", "aud": "client"})
    c.headers["Authorization"] = "Bearer fixture"
    ws = f"/api/v1/workspaces/{wid}"
    pids = [c.post(ws+"/projects", json={"name": key.title(), "key": key, "description": "Ships " + key}).json()["id"]
            for key in keys]
    return c, ws, pids


def grant(c, ws, pids):
    assert c.put(ws+"/agents", json={"subject": SUBJECT, "permission": "claim", "project_ids": pids}).status_code == 200


def human():
    app.dependency_overrides[auth.identity] = lambda: "alice"


def hermes():
    app.dependency_overrides.clear()


def expire(task_id):
    from projectboard.agent_models import Lease
    with core.session_factory()() as db, db.begin():
        db.get(Lease, UUID(task_id)).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)


def test_work_pack_progress_and_rejected_result_come_back(client, monkeypatch):
    monkeypatch.setenv("HERMES_TYPED_HANDOFF_REQUIRED", "false")  # the older protocol, still available when switched off
    c, ws, (pid,) = setup(client, monkeypatch)
    grant(c, ws, [pid])
    base = "/api/v1/projects/" + pid
    from projectboard.repository_models import ProjectRepository, Repository
    with core.session_factory()() as db, db.begin():
        repo = Repository(workspace_id=UUID(ws.rsplit("/", 1)[1]), provider="gitea", instance="https://git.test",
                          external_id="7", full_name="team/app", default_branch="main", private=True)
        db.add(repo); db.flush()
        db.add(ProjectRepository(project_id=UUID(pid), repository_id=repo.id))
    parent = c.post(base+"/tasks", json={"title": "Epic", "status": "backlog"}).json()["id"]
    tid = c.post(base+"/tasks", json={"title": "Build", "description": "Add the page", "status": "ready"}).json()["id"]
    path = base + "/tasks/" + tid
    assert c.put(path+"/relations", json={"parent_id": parent}).status_code == 200
    item = c.post(path+"/checklist", json={"title": "Tests"}).json()["id"]
    criterion = c.post(path+"/criteria", json={"description": "Page renders"}).json()["id"]
    assert c.post(path+"/comments", json={"body": "Use the existing layout"}).status_code == 201

    hermes()
    queue = c.get(ws+"/agent-queue").json()["tasks"]
    assert [(row["id"], row["project"]["key"]) for row in queue][0] == (tid, "FLOW")
    token = c.post(path+"/lease/claim", json={}).json()["token"]
    lease = {"X-Task-Lease": token}
    pack = c.get(path+"/agent-work-pack").json()
    assert pack["repositories"] == [{"full_name": "team/app", "provider": "gitea", "instance": "https://git.test", "default_branch": "main"}]
    assert pack["project"]["description"] == "Ships FLOW"
    assert pack["parent"]["title"] == "Epic"
    assert [(row["body"], row["kind"], row["own"]) for row in pack["comments"]] == [("Use the existing layout", "member", False)]
    assert pack["criteria"][0]["passed"] is False and pack["criteria"][0]["last_review"] is None

    # Progress on its own lease leaves the claim valid.
    assert c.patch(path+"/checklist/"+item, headers=lease, json={"done": True}).json()["done"] is True
    assert c.post(path+"/comments", headers=lease, json={"body": "Started on the page"}).status_code == 201
    assert c.post(path+"/criteria/"+criterion+"/evidence", headers=lease, json={"kind": "test", "reference": "npm test"}).status_code == 201
    assert c.get(path+"/verification").status_code == 200
    beat = c.post(path+"/lease/heartbeat", json={"token": token}).json()
    assert beat["new_comments"] == 0
    # Still no general edits.
    assert c.put(path+"/checklist/"+item, headers=lease, json={"title": "Renamed", "done": True}).status_code == 403
    assert c.get(base+"/tasks").status_code == 403

    human()
    assert c.post(path+"/comments", json={"body": "Also dark mode please"}).status_code == 201
    hermes()
    beat = c.post(path+"/lease/heartbeat", json={"token": token}).json()
    assert beat["new_comments"] == 1
    assert c.post(path+"/lease/handoff", json={"token": token, "note": "Page added in team/app#3"}).json() == {"released": True}

    human()
    assert c.get(path).json()["status"] == "verification"
    evidence = c.get(path+"/verification").json()["criteria"][0]["evidence"][0]["id"]
    assert c.post(path+"/evidence/"+evidence+"/reviews", json={"decision": "rejected", "note": "Dark mode missing"}).status_code == 201
    assert c.get(path).json()["status"] == "in_progress"

    hermes()
    assert [row["id"] for row in c.get(base+"/agent-ready-tasks").json()["tasks"]][0] == tid
    c.post(path+"/lease/claim", json={}).raise_for_status()
    review = c.get(path+"/agent-work-pack").json()["criteria"][0]["last_review"]
    assert review == {"decision": "rejected", "note": "Dark mode missing"}


def test_question_parks_card_until_a_person_answers(client, monkeypatch):
    c, ws, (pid,) = setup(client, monkeypatch)
    grant(c, ws, [pid])
    base = "/api/v1/projects/" + pid
    tid = c.post(base+"/tasks", json={"title": "Unclear", "status": "ready"}).json()["id"]
    path = base + "/tasks/" + tid
    hermes()
    token = c.post(path+"/lease/claim", json={}).json()["token"]
    assert c.post(path+"/lease/block", json={"token": token, "note": " "}).status_code == 422
    assert c.post(path+"/lease/block", json={"token": token, "note": "Which API version?"}).json() == {"released": True}
    assert c.get(base+"/agent-ready-tasks").json()["tasks"] == []
    human()
    card = c.get(path).json()
    assert card["status"] == "ready"
    assert c.get(path+"/plan").json()["assignee"] == SUBJECT
    assert c.get(path+"/details").json()["blocker"] == "Which API version?"
    assert [row["body"] for row in c.get(path+"/comments").json()] == ["Which API version?"]
    assert c.post(path+"/comments", json={"body": "Version 2"}).status_code == 201
    assert c.put(path+"/relations", json={"blocker": None}).status_code == 200
    hermes()
    assert [row["id"] for row in c.get(base+"/agent-ready-tasks").json()["tasks"]] == [tid]
    assert c.post(path+"/lease/claim", json={}).status_code == 200


def test_changed_task_frees_the_lease_and_fruitless_attempts_stop(client, monkeypatch):
    c, ws, (pid,) = setup(client, monkeypatch)
    grant(c, ws, [pid])
    base = "/api/v1/projects/" + pid
    changed = c.post(base+"/tasks", json={"title": "Changes", "status": "ready"}).json()["id"]
    stuck = c.post(base+"/tasks", json={"title": "Stuck", "status": "ready"}).json()["id"]
    hermes()
    token = c.post(base+"/tasks/"+changed+"/lease/claim", json={}).json()["token"]
    human()
    assert c.post(base+"/tasks/"+changed+"/criteria", json={"description": "Also works offline"}).status_code == 201
    hermes()
    response = c.post(base+"/tasks/"+changed+"/lease/heartbeat", json={"token": token})
    assert (response.status_code, response.json()["detail"]) == (409, "Task changed since claim")
    # The lease is gone at once: Hermes re-claims and reads the new instructions.
    assert c.post(base+"/tasks/"+changed+"/lease/claim", json={}).status_code == 200

    path = base + "/tasks/" + stuck
    for _ in range(agent_routes.MAX_ATTEMPTS):
        assert c.post(path+"/lease/claim", json={}).status_code == 200
        expire(stuck)
    response = c.post(path+"/lease/claim", json={})
    assert (response.status_code, response.json()["detail"]) == (409, "Task blocked after repeated attempts")
    assert stuck not in [row["id"] for row in c.get(base+"/agent-ready-tasks").json()["tasks"]]
    human()
    assert c.get(path+"/details").json()["blocker"].startswith("Hermes stopped after 3 attempts")
    assert c.put(path+"/relations", json={"blocker": None}).status_code == 200
    hermes()
    assert c.post(path+"/lease/claim", json={}).status_code == 200


def test_one_queue_across_granted_projects(client, monkeypatch):
    c, ws, (low, high, hidden) = setup(client, monkeypatch, ("LOW", "HIGH", "HIDDEN"))
    grant(c, ws, [low, high])

    def task(pid, title, priority="normal", status="ready"):
        return c.post("/api/v1/projects/"+pid+"/tasks", json={"title": title, "priority": priority, "status": status}).json()["id"]
    later = task(low, "Backlog", status="backlog")
    normal = task(low, "Normal")
    urgent = task(high, "Urgent", "critical")
    task(hidden, "Not granted", "critical")
    hermes()
    assert [row["id"] for row in c.get(ws+"/agent-queue").json()["tasks"]] == [urgent, normal, later]
    c.post("/api/v1/projects/"+low+"/tasks/"+normal+"/lease/claim", json={}).raise_for_status()
    expire(normal)
    assert [row["id"] for row in c.get(ws+"/agent-queue?limit=2").json()["tasks"]] == [normal, urgent]
    human()
    assert c.get(ws+"/agent-queue").status_code == 403


def test_priority_change_releases_claim_before_heartbeat_or_handoff(client, monkeypatch):
    from projectboard.core_models import Task
    from projectboard.agent_models import Lease
    c, ws, (pid,) = setup(client, monkeypatch)
    grant(c, ws, [pid])
    base = "/api/v1/projects/" + pid
    for action in ("heartbeat", "handoff"):
        human()
        tid = c.post(base+"/tasks", json={"title": "Changed priority " + action,
                                         "status": "ready", "priority": "normal"}).json()["id"]
        path = base + "/tasks/" + tid
        hermes()
        token = c.post(path+"/lease/claim", json={}).json()["token"]
        with core.session_factory()() as db, db.begin():
            db.get(Task, UUID(tid)).priority = "high"
        result = c.post(path+"/lease/"+action, json={"token": token, "note": "Stale result"})
        assert (result.status_code, result.json()["detail"]) == (409, "Task changed since claim")
        with core.session_factory()() as db:
            assert db.get(Lease, UUID(tid)) is None
            assert db.get(Task, UUID(tid)).status == "in_progress"
        complex_queue = c.get(ws+"/agent-queue?lane=complex").json()["tasks"]
        assert tid in [row["id"] for row in complex_queue]
        token = c.post(path+"/lease/claim", json={}).json()["token"]
        assert c.post(path+"/lease/heartbeat", json={"token": token}).status_code == 200


def test_legacy_claim_hash_remains_compatible_on_upgrade(client, monkeypatch):
    from projectboard.core_models import Task
    from projectboard.agent_models import Lease
    c, ws, (pid,) = setup(client, monkeypatch)
    grant(c, ws, [pid])
    base = "/api/v1/projects/" + pid
    tid = c.post(base+"/tasks", json={"title": "Existing legacy claim", "status": "ready"}).json()["id"]
    path = base + "/tasks/" + tid
    hermes()
    token = c.post(path+"/lease/claim", json={}).json()["token"]
    # Simulate the original deployed hash, not a crafted lease credential.
    with core.session_factory()() as db, db.begin():
        lease = db.get(Lease, UUID(tid))
        task = db.get(Task, UUID(tid))
        lease.claim_snapshot = agent_routes._snapshot_hash(agent_routes._snapshot_values(db, task))
    assert c.post(path+"/lease/heartbeat", json={"token": token}).status_code == 200
    human()
    assert c.post(path+"/criteria", json={"description": "Changed acceptance"}).status_code == 201
    hermes()
    assert c.post(path+"/lease/heartbeat", json={"token": token}).status_code == 409
