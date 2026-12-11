from datetime import datetime, timezone

from test_core_api import client

from projectboard import core, project_export
from projectboard.agent_models import Agent, Lease
from projectboard.integration_models import Integration, IntegrationEvent
from projectboard.models import Membership, Workspace

def test_full_project_export_scopes_data_and_omits_credentials(client, monkeypatch):
    browser, workspace = client
    monkeypatch.setattr(project_export, "session_factory", core.session_factory)
    project = browser.post(f"/api/v1/workspaces/{workspace}/projects", json={"key": "EX", "name": "Export me"}).json()
    base = f"/api/v1/projects/{project['id']}"
    task = browser.post(base + "/tasks", json={"title": "Project-only task"}).json()
    browser.post(base + "/tasks/" + task["id"] + "/checklist", json={"title": "Inspect bundle"})
    from uuid import UUID
    with core.session_factory()() as db, db.begin():
        other = Workspace(name="Other tenant")
        db.add(other)
        db.flush()
        db.add_all([
            Membership(workspace_id=other.id, subject="alice", role="owner"),
            Membership(workspace_id=UUID(workspace), subject="viewer", role="viewer"),
        ])
        other_id = other.id
        agent = Agent(workspace_id=UUID(workspace), subject="agent", permission="claim")
        integration = Integration(project_id=UUID(project["id"]), source="projectbrain", enabled=True)
        db.add_all([agent, integration])
        db.flush()
        now = datetime.now(timezone.utc)
        lease = Lease(task_id=UUID(task["id"]), agent_id=agent.id, expires_at=now)
        db.add(lease)
        db.add(IntegrationEvent(
            integration_id=integration.id, external_id="document-1", kind="evidence",
            payload={"title": "Provider record", "authorization": "sensitive-test-marker"},
            received_at=now, next_attempt=now,
        ))
        db.flush()
        lease_token = str(lease.token)

    other_project = browser.post(f"/api/v1/workspaces/{other_id}/projects", json={"key": "NO", "name": "Other project"}).json()
    browser.post(f"/api/v1/projects/{other_project['id']}/tasks", json={"title": "Other project secret"})
    response = browser.get(base + "/export")
    assert response.status_code == 200
    assert response.headers["content-disposition"] == 'attachment; filename="projectboard-EX.json"'
    assert response.headers["cache-control"] == "no-store"
    export = response.json()
    assert export["format"] == "projectboard-project"
    assert export["project"]["id"] == project["id"]
    assert [row["title"] for row in export["tasks"]] == ["Project-only task"]
    assert export["checklist"][0]["title"] == "Inspect bundle"
    assert export["integration_events"][0]["payload"] == {"title": "Provider record"}
    assert "Other project secret" not in response.text
    assert "sensitive-test-marker" not in response.text
    assert lease_token not in response.text
    from projectboard.auth import identity
    from projectboard.main import app
    app.dependency_overrides[identity] = lambda: "viewer"
    assert browser.get(base + "/export").status_code == 403
