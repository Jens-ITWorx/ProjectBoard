"""PB-1601: stale edits and stale undos must never erase work."""
from test_core_api import client  # noqa: F401
from projectboard import core, task_table
from projectboard.auth import identity
from projectboard.main import app


def create(client):
    c, wid = client
    pid = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Editing"}).json()["id"]
    project = f"/api/v1/projects/{pid}"
    task = c.post(project + "/tasks", json={"title": "Original", "priority": "high", "status": "in_progress"}).json()
    return c, project, task["id"]


def test_conditional_partial_updates(client):
    c, project, tid = create(client)
    target = project + "/tasks/" + tid
    assert c.get(target).json()["title"] == "Original"
    assert c.put(target, json={"description": "Peer", "expected": {"description": ""}}).status_code == 200
    change = {"title": "Renamed", "expected": {"title": "Original"}}
    result = c.put(target, json=change).json()
    assert (result["title"], result["priority"], result["description"]) == ("Renamed", "high", "Peer")
    assert c.put(target, json=change).status_code == 409
    assert c.put(target, json={"title": "Later"}).status_code == 200
    assert c.put(target, json={"title": "Original", "expected": {"title": "Renamed"}}).status_code == 409
    for bad in [{"title": "  "}, {"title": None}, {"description": None}, {}, {"priority": "low", "expected": {}}]:
        assert c.put(target, json=bad).status_code == 422
    assert c.get(target).json()["title"] == "Later"
    app.dependency_overrides[identity] = lambda: "someone-else"
    assert c.get(target).status_code == 403
    assert c.put(target, json={"description": "x"}).status_code == 403


def test_blocked_table_and_guarded_relations_and_bulk(client, monkeypatch):
    monkeypatch.setattr(task_table, "session_factory", core.session_factory)
    c, project, tid = create(client)
    tasks = project + "/tasks"
    target = tasks + "/" + tid
    dep = c.post(tasks, json={"title": "First"}).json()["id"]
    assert c.put(target + "/relations", json={"prerequisites": [dep], "expected": {}}).status_code == 200
    assert c.put(target + "/relations", json={"blocker": "stale", "expected": {}}).status_code == 409
    assert c.put(target, json={"status": "done"}).status_code == 409
    assert c.put(target, json={"title": "Title only"}).status_code == 200
    rows = c.get(project + "/task-table").json()["tasks"]
    assert [row["blocked"] for row in rows] == [True, False]
    request = {"task_ids": [tid, dep], "priority": "low", "expected": {tid: {"priority": "high"}, dep: {"priority": "normal"}}}
    assert c.post(tasks + "/bulk", json=request).status_code == 200
    assert c.post(tasks + "/bulk", json=request).status_code == 409
