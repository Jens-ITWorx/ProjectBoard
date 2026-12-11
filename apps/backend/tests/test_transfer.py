import json
from pathlib import Path

from test_core_api import client

from projectboard import core


def create_project(browser, workspace, key):
    response = browser.post(f"/api/v1/workspaces/{workspace}/projects", json={"name": key, "key": key})
    assert response.status_code == 201
    return f"/api/v1/projects/{response.json()['id']}"


def test_roadmap_import_preview_replay_and_snapshot(client, monkeypatch):
    from projectboard import transfer_routes

    monkeypatch.setattr(transfer_routes, "session_factory", core.session_factory)
    browser, workspace = client
    source = create_project(browser, workspace, "PB")
    target = create_project(browser, workspace, "COPY")

    roadmap = Path(__file__).resolve().parent / "fixtures" / "roadmap.json"
    payload = {"format": "roadmap", "document": roadmap.read_text(encoding="utf-8")}
    expected = len(json.loads(payload["document"])["tasks"])
    preview = browser.post(source + "/imports/preview", json=payload)
    assert preview.status_code == 200
    assert preview.json()["new"] == expected
    assert browser.get(source + "/tasks").json() == []

    applied = browser.post(source + "/imports", json=payload)
    assert applied.status_code == 200
    assert applied.json()["created"] == expected
    assert browser.post(source + "/imports", json=payload).json()["duplicates"] == expected
    snapshot = browser.get(source + "/snapshot").json()
    assert len(snapshot["tasks"]) == expected
    assert snapshot["tasks"][1]["prerequisites"] == ["PB-0101"]
    assert snapshot["tasks"][0]["checklist"]

    result = browser.post(target + "/imports", json={"format": "snapshot", "document": json.dumps(snapshot)})
    assert result.status_code == 200
    assert result.json()["created"] == expected
    assert browser.get(target + "/snapshot").json() == snapshot


def test_markdown_and_invalid_dependency_are_atomic(client, monkeypatch):
    from projectboard import transfer_routes

    monkeypatch.setattr(transfer_routes, "session_factory", core.session_factory)
    browser, workspace = client
    project = create_project(browser, workspace, "MD")
    payload = {"format": "markdown", "document": "# To do\n- [ ] Ship release\n- [x] Ship release\n"}
    assert browser.post(project + "/imports/preview", json=payload).json()["duplicates"] == 1
    assert browser.post(project + "/imports", json=payload).json()["created"] == 1
    tasks = browser.get(project + "/tasks").json()
    assert [task["status"] for task in tasks] == ["backlog"]

    invalid = {"schema_version": 1, "tasks": [
        {"source_id": "valid", "title": "Never persisted"},
        {"source_id": "missing", "title": "Invalid dependency", "prerequisites": ["unknown"]},
    ]}
    response = browser.post(project + "/imports", json={"format": "snapshot", "document": json.dumps(invalid)})
    assert response.status_code == 422
    assert browser.get(project + "/tasks").json() == tasks
