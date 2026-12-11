from test_core_api import client

from projectboard import agent_routes, core, integration_routes, planning_routes, repository_routes, ux_routes, verification_routes
from projectboard.auth import identity
from projectboard.main import app
from projectboard.models import Membership, Workspace


def test_cross_workspace_boundaries(client, monkeypatch):
    browser, workspace = client
    for module in (agent_routes, integration_routes, planning_routes, repository_routes, ux_routes, verification_routes):
        monkeypatch.setattr(module, "session_factory", core.session_factory)

    project = browser.post(f"/api/v1/workspaces/{workspace}/projects", json={"name": "Private project", "key": "PR"})
    assert project.status_code == 201
    project_url = f"/api/v1/projects/{project.json()['id']}"
    task = browser.post(project_url + "/tasks", json={"title": "Private task"})
    assert task.status_code == 201
    task_url = project_url + "/tasks/" + task.json()["id"]

    with core.session_factory()() as db, db.begin():
        other = Workspace(name="Other")
        db.add(other)
        db.flush()
        other_id = other.id
        db.add(Membership(workspace_id=other_id, subject="bob", role="owner"))

    app.dependency_overrides[identity] = lambda: "bob"
    assert [row["id"] for row in browser.get("/api/v1/workspaces").json()] == [str(other_id)]

    for path in (
        f"/api/v1/workspaces/{workspace}/search?q=Private",
        f"/api/v1/workspaces/{workspace}/repositories",
        f"/api/v1/workspaces/{workspace}/agents",
        project_url + "/tasks",
        project_url + "/repositories",
        project_url + "/agent-context",
        project_url + "/activity",
        project_url + "/notifications",
        project_url + "/integrations",
        project_url + "/integration-health",
        project_url + "/release-readiness",
        task_url + "/details",
        task_url + "/verification",
        task_url + "/plan",
    ):
        assert browser.get(path).status_code == 403, path

    for method, path, body in (
        ("PUT", project_url + "/integrations/repopulse", {"enabled": False}),
        ("PUT", task_url + "/board-position", {"direction": 1}),
        ("PUT", task_url + "/relations", {"blocker": "unrelated"}),
        ("PUT", task_url + "/plan", {"assignee": "bob"}),
        ("POST", task_url + "/criteria", {"description": "Unrelated criterion"}),
        ("POST", project_url + "/notifications/read", None),
        ("POST", project_url + "/tasks", {"title": "Unrelated change"}),
    ):
        assert browser.request(method, path, json=body).status_code == 403, path

    other_project = browser.post(f"/api/v1/workspaces/{other_id}/projects", json={"name": "Other project", "key": "OP"})
    assert other_project.status_code == 201
    other_tasks_url = f"/api/v1/projects/{other_project.json()['id']}/tasks"
    assert browser.get(other_tasks_url + "/" + task.json()["id"] + "/details").status_code == 404
    other_task = browser.post(other_tasks_url, json={"title": "Other task"})
    assert other_task.status_code == 201
    assert browser.put(
        other_tasks_url + "/" + other_task.json()["id"] + "/relations",
        json={"parent_id": task.json()["id"], "prerequisites": [task.json()["id"]]},
    ).status_code == 422

    app.dependency_overrides[identity] = lambda: "alice"
    assert [row["id"] for row in browser.get(project_url + "/tasks").json()] == [task.json()["id"]]
    assert browser.get(task_url + "/details").json()["blocker"] is None
