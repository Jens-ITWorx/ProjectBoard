import hashlib
import hmac
import json
from datetime import datetime
from uuid import UUID, uuid4
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from test_core_api import client  # noqa: F401
from projectboard import agent_routes, comments, core, issue_routes, repository_routes, webhooks
from projectboard.auth import identity
from projectboard.issue_models import IssueSync, TaskComment
from projectboard.main import app
from projectboard.models import Membership
from projectboard.repository_models import Repository


def setup(c, wid, monkeypatch):
    for module in (agent_routes, comments, issue_routes, repository_routes, webhooks):
        monkeypatch.setattr(module, "session_factory", core.session_factory)
    project = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Sync", "key": "PB"}).json()
    other = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Hidden", "key": "HID"}).json()
    return project, other


def test_delegated_agent_scope_inbox_comments_and_search(client, monkeypatch):
    c, wid = client
    monkeypatch.setenv("OIDC_DELEGATED_CLIENTS", '{"chatgpt-client":"chatgpt"}')
    project, other = setup(c, wid, monkeypatch)
    base = f"/api/v1/projects/{project['id']}"
    task = c.post(base + "/tasks", json={"title": "Searchable work"}).json()
    c.post(f"/api/v1/projects/{other['id']}/tasks", json={"title": "Searchable secret"})
    assert c.post(base + f"/tasks/{task['id']}/comments", json={"body": "Human note"}).json()["author_kind"] == "member"

    # A delegated identity without an agent grant has no access, even with a membership.
    factory = core.session_factory()
    with factory() as db, db.begin():
        db.add(Membership(workspace_id=UUID(wid), subject="chatgpt:alice", role="owner"))
    app.dependency_overrides[identity] = lambda: "chatgpt:alice"
    assert c.get(base + "/tasks").status_code == 403
    assert c.get("/api/v1/workspaces").json() == []
    assert c.get("/api/v1/search", params={"q": "Searchable"}).json() == {"results": []}

    app.dependency_overrides[identity] = lambda: "alice"
    grant = {"subject": "chatgpt:alice", "permission": "read", "project_ids": [project["id"]]}
    assert c.put(f"/api/v1/workspaces/{wid}/agents", json=grant).status_code == 200
    app.dependency_overrides[identity] = lambda: "chatgpt:alice"
    found = c.get("/api/v1/search", params={"q": "searchable"}).json()["results"]
    assert [row["key"] for row in found] == ["PB-0001"]
    assert c.get("/api/v1/search", params={"q": "pb-0001"}).json()["results"][0]["title"] == "Searchable work"
    assert c.get("/api/v1/search", params={"q": "%"}).json()["results"] == []
    assert c.post(base + "/tasks/inbox", json={"title": "Read cannot write"}).status_code == 403

    app.dependency_overrides[identity] = lambda: "alice"
    assert c.put(f"/api/v1/workspaces/{wid}/agents", json=dict(grant, permission="claim")).status_code == 200
    app.dependency_overrides[identity] = lambda: "chatgpt:alice"
    proposed = c.post(base + "/tasks/inbox", json={"title": "Proposed by ChatGPT"})
    assert proposed.status_code == 201 and proposed.json()["status"] == "inbox"
    assert c.post(base + "/tasks", json={"title": "Backlog is for people"}).status_code == 403
    assert c.post(f"/api/v1/projects/{other['id']}/tasks/inbox", json={"title": "Out of scope"}).status_code == 403
    comments = base + f"/tasks/{task['id']}/comments"
    assert c.post(comments, json={"body": "Without lease"}).status_code == 409
    lease = c.post(base + f"/tasks/{task['id']}/lease/claim", json={}).json()["token"]
    added = c.post(comments, json={"body": "With lease"}, headers={"X-Task-Lease": lease})
    assert added.status_code == 201 and added.json()["author_kind"] == "agent" and added.json()["issue_state"] is None
    assert [row["body"] for row in c.get(comments).json()] == ["Human note", "With lease"]
    pack = c.get(base + f"/tasks/{task['id']}/agent-work-pack").json()
    assert pack["issue"] is None
    assert c.put(base + "/issue-sync", json={"repository_id": str(uuid4())}).status_code == 403
    app.dependency_overrides[identity] = lambda: "alice"


def test_issue_sync_configuration_and_webhook_hint(client, monkeypatch):
    c, wid = client
    monkeypatch.setenv("GITEA_BASE_URL", "https://git.example")
    project, other = setup(c, wid, monkeypatch)
    base = f"/api/v1/projects/{project['id']}"
    factory = core.session_factory()
    with factory() as db, db.begin():
        repo = Repository(workspace_id=UUID(wid), provider="gitea", instance="https://git.example", external_id="42",
                          full_name="owner/repo", default_branch="main", private=True)
        github = Repository(workspace_id=UUID(wid), provider="github", instance="https://api.github.com", external_id="1",
                            full_name="owner/other", default_branch="main", private=False)
        db.add_all([repo, github]); db.flush()
        rid, gid = str(repo.id), str(github.id)
    assert c.get(base + "/issue-sync").json() == {"enabled": False}
    assert c.put(base + "/issue-sync", json={"repository_id": rid}).status_code == 404
    c.put(base + f"/repositories/{rid}")
    c.put(base + f"/repositories/{gid}")
    assert c.put(base + "/issue-sync", json={"repository_id": gid}).status_code == 422
    enabled = c.put(base + "/issue-sync", json={"repository_id": rid})
    assert enabled.status_code == 200 and enabled.json()["repository"] == "owner/repo"
    c.put(f"/api/v1/projects/{other['id']}/repositories/{rid}")
    assert c.put(f"/api/v1/projects/{other['id']}/issue-sync", json={"repository_id": rid}).status_code == 409
    task = c.post(base + "/tasks", json={"title": "T"}).json()
    assert c.post(base + f"/tasks/{task['id']}/comments", json={"body": "Mirror me"}).json()["issue_state"] == "pending"

    secret = "s" * 32
    monkeypatch.setenv("GITEA_WEBHOOK_SECRET", secret)
    monkeypatch.setattr(webhooks, "insert", sqlite_insert)
    raw = json.dumps({"repository": {"id": 42}, "action": "closed"}).encode()
    signature = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    headers = {"X-Gitea-Signature": signature, "X-Gitea-Delivery": "d-1", "X-Gitea-Event": "issues"}
    with factory() as db, db.begin():
        db.get(IssueSync, UUID(project["id"])).sync_after = datetime(2099, 1, 1)
    assert c.post("/api/v1/webhooks/gitea", content=raw, headers=headers).status_code == 202
    with factory() as db:
        due = db.get(IssueSync, UUID(project["id"])).sync_after
        assert due.year < 2099
    with factory.begin() as db:
        db.get(IssueSync, UUID(project["id"])).sync_after = datetime(2099, 1, 1)
        db.get(Repository, UUID(rid)).sync_after = datetime(2099, 1, 1)
    assert c.post("/api/v1/webhooks/gitea", content=raw, headers=headers).status_code == 202
    with factory() as db:
        assert db.get(IssueSync, UUID(project["id"])).sync_after.year == 2099
    headers.update({"X-Gitea-Delivery": "d-2", "X-Gitea-Event": "push"})
    assert c.post("/api/v1/webhooks/gitea", content=raw, headers=headers).status_code == 202
    with factory() as db:
        assert db.get(Repository, UUID(rid)).sync_after.year < 2099

    assert c.delete(base + f"/repositories/{rid}").status_code == 204
    assert c.get(base + "/issue-sync").json() == {"enabled": False}
    with factory() as db:
        assert db.scalar(select(TaskComment.issue_state)) == "pending"

