"""Hermes must not deliver evidence for a project or repository context replaced during a claim."""
from datetime import datetime, timezone
from uuid import UUID

from test_core_api import client  # noqa: F401
from test_hermes_flow import setup, grant, hermes, human
from projectboard import core, agent_routes
from projectboard.agent_models import Lease
from projectboard.core_models import Project, Task
from projectboard.repository_models import ProjectRepository, Repository


def fixture(client, monkeypatch):
    c, ws, (pid,) = setup(client, monkeypatch)
    grant(c, ws, [pid])
    base = "/api/v1/projects/" + pid + "/tasks"
    tid = c.post(base, json={"title": "Review repository context", "status": "ready"}).json()["id"]
    path = base + "/" + tid
    criterion = c.post(path + "/criteria", json={"description": "Test correct repository"}).json()["id"]
    with core.session_factory()() as db, db.begin():
        repo = Repository(workspace_id=UUID(ws.rsplit("/", 1)[1]), provider="gitea", instance="https://git.test",
                          external_id="42", full_name="team/app", default_branch="main", private=True)
        db.add(repo)
        db.flush()
        rid = repo.id
        db.add(ProjectRepository(project_id=UUID(pid), repository_id=rid))
    hermes()
    token = c.post(path+"/lease/claim", json={}).json()["token"]
    return c, pid, tid, path, criterion, rid, token


def test_changed_repository_invalidates_protected_evidence_and_comment(client, monkeypatch):
    c, pid, tid, path, criterion, rid, token = fixture(client, monkeypatch)
    headers = {"X-Task-Lease": token}
    with core.session_factory()() as db, db.begin():
        db.get(Repository, rid).default_branch = "release"
    evidence = c.post(path+"/criteria/"+criterion+"/evidence", headers=headers,
                      json={"kind": "test", "reference": "Old main tests"})
    assert evidence.status_code == 409 and "context changed" in evidence.json()["detail"]
    assert c.post(path+"/comments", headers=headers, json={"body": "Old revision result"}).status_code == 409
    assert c.post(path+"/lease/heartbeat", json={"token": token}).status_code == 409
    with core.session_factory()() as db:
        assert db.get(Lease, UUID(tid)) is None
    new_token = c.post(path+"/lease/claim", json={}).json()["token"]
    assert c.get(path+"/agent-work-pack").json()["repositories"][0]["default_branch"] == "release"
    assert c.post(path+"/comments", headers={"X-Task-Lease": new_token},
                  json={"body": "New revision result"}).status_code == 201


def test_project_instructions_change_prevents_stale_handoff(client, monkeypatch):
    c, pid, tid, path, criterion, rid, token = fixture(client, monkeypatch)
    with core.session_factory()() as db, db.begin():
        db.get(Project, UUID(pid)).description = "New project-wide requirement"
    result = c.post(path+"/lease/handoff", json={"token": token, "note": "Old result"})
    assert (result.status_code, result.json()["detail"]) == (409, "Task changed since claim")
    with core.session_factory()() as db:
        assert db.get(Lease, UUID(tid)) is None
        assert db.get(Task, UUID(tid)).status == "in_progress"
    human()
    assert c.get(path+"/comments").json() == []


def test_unlinking_repository_invalidates_claim_but_sync_metadata_does_not(client, monkeypatch):
    c, pid, tid, path, criterion, rid, token = fixture(client, monkeypatch)
    with core.session_factory()() as db, db.begin():
        db.get(Repository, rid).synced_at = datetime.now(timezone.utc)
    assert c.post(path+"/lease/heartbeat", json={"token": token}).status_code == 200
    with core.session_factory()() as db, db.begin():
        db.delete(db.get(ProjectRepository, (UUID(pid), rid)))
    assert c.post(path+"/lease/heartbeat", json={"token": token}).status_code == 409
    assert c.post(path+"/lease/claim", json={}).status_code == 200
    assert c.get(path+"/agent-work-pack").json()["repositories"] == []


def test_existing_priority_snapshot_survives_upgrade_until_reclaim(client, monkeypatch):
    c, pid, tid, path, criterion, rid, token = fixture(client, monkeypatch)
    with core.session_factory()() as db, db.begin():
        task = db.get(Task, UUID(tid))
        db.get(Lease, UUID(tid)).claim_snapshot = agent_routes._snapshot_hash(
            agent_routes._snapshot_values(db, task) + [{"priority": task.priority}])
    assert c.post(path+"/lease/heartbeat", json={"token": token}).status_code == 200
    assert c.post(path+"/comments", headers={"X-Task-Lease": token},
                  json={"body": "Legacy active lease"}).status_code == 201
