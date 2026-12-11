from test_core_api import client

from projectboard import core, planning_routes


def test_project_dependency_view(client, monkeypatch):
    browser, workspace = client
    monkeypatch.setattr(planning_routes, "session_factory", core.session_factory)
    project = browser.post(f"/api/v1/workspaces/{workspace}/projects", json={"name": "Planning", "key": "PL"}).json()
    base = f"/api/v1/projects/{project['id']}"
    parent = browser.post(base + "/tasks", json={"title": "Prepare"}).json()
    child = browser.post(base + "/tasks", json={"title": "Deliver"}).json()
    relation = browser.put(
        f"{base}/tasks/{child['id']}/relations",
        json={"parent_id": parent["id"], "prerequisites": [parent["id"]], "blocker": "Await review"},
    )
    assert relation.status_code == 200
    view = browser.get(base + "/dependencies")
    assert view.status_code == 200
    assert view.json() == {"tasks": [{
        "task": {"id": child["id"], "key": "PL-0002", "title": "Deliver"},
        "parent": {"id": parent["id"], "key": "PL-0001", "title": "Prepare"},
        "prerequisites": [{"id": parent["id"], "key": "PL-0001", "title": "Prepare"}],
        "blocker": "Await review",
    }], "has_more": False}
