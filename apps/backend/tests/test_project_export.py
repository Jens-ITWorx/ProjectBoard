import os
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from test_core_api import client

from projectboard import core, project_export, request_context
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


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Dedicated PostgreSQL required")
def test_export_snapshot_precedes_actor_query_and_resets_on_return(monkeypatch):
    engine = create_engine(os.environ["TEST_DATABASE_URL"], pool_size=1, max_overflow=0)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(project_export, "session_factory", lambda: factory)
    monkeypatch.setattr(request_context, "current", lambda: {"subject": "export-owner"})

    def check_snapshot(db, pid, subject, roles):
        assert db.scalar(text("SHOW transaction_isolation")) == "repeatable read"
        assert db.scalar(text("SHOW transaction_read_only")) == "on"
        assert db.scalar(text("SELECT current_setting('projectboard.actor')")) == subject
        raise HTTPException(status_code=404)

    monkeypatch.setattr(project_export, "get_project", check_snapshot)
    try:
        with pytest.raises(HTTPException) as exc:
            project_export.export_project(uuid4(), "export-owner")
        assert exc.value.status_code == 404
        with engine.connect() as conn:
            assert conn.scalar(text("SHOW transaction_read_only")) == "off"
            assert conn.scalar(text("SHOW transaction_isolation")) == engine.dialect.default_isolation_level.lower()
            assert not conn.scalar(text("SELECT current_setting('projectboard.actor', true)"))
    finally:
        engine.dispose()
