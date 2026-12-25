"""PB-0903. Re-read the actual downloaded snapshot in an independent project."""
import pytest
from test_core_api import client
from test_transfer import create_project

from projectboard import core, transfer_routes


@pytest.fixture
def projects(client, monkeypatch):
    monkeypatch.setattr(transfer_routes, "session_factory", core.session_factory)
    browser, workspace = client
    return browser, create_project(browser, workspace, "SRC"), create_project(browser, workspace, "DST")


def test_native_snapshot_replay_preserves_links_and_checked_items(projects):
    browser, source, target = projects
    parent = browser.post(source + "/tasks", json={"title": "Café"}).json()
    child = browser.post(source + "/tasks", json={
        "title": "Validate", "description": "First line\nSecond line", "priority": "high",
        "status": "in_progress",
    }).json()
    path = source + "/tasks/" + child["id"]
    assert browser.put(path + "/relations", json={
        "parent_id": parent["id"], "prerequisites": [parent["id"]],
    }).is_success
    assert browser.post(path + "/checklist", json={"title": "Reviewed", "done": True}).is_success

    downloaded = browser.get(source + "/snapshot")
    assert downloaded.is_success
    root, leaf = downloaded.json()["tasks"]
    assert leaf["parent"] == root["source_id"]
    assert leaf["prerequisites"] == [root["source_id"]]
    assert leaf["checklist"] == [{"title": "Reviewed", "done": True}]
    assert leaf["priority"] == "high" and leaf["description"] == child["description"]

    payload = {"format": "snapshot", "document": downloaded.text}
    assert browser.post(target + "/imports/preview", json=payload).json()["new"] == 2
    assert browser.get(target + "/tasks").json() == []
    assert browser.post(target + "/imports", json=payload).json() == {"created": 2, "duplicates": 0}
    assert browser.post(target + "/imports", json=payload).json() == {"created": 0, "duplicates": 2}
    assert browser.get(target + "/snapshot").json() == downloaded.json()
    assert {task["status"] for task in browser.get(target + "/tasks").json()} == {"backlog"}


def test_snapshot_refuses_document_too_large_to_reimport(projects):
    browser, source, _ = projects
    for i in range(50):
        assert browser.post(source + "/tasks", json={"title": str(i), "description": "a" * 20000}).is_success
    response = browser.get(source + "/snapshot")
    assert response.status_code == 413
