from datetime import date

from test_core_api import client

from projectboard import core, planning_routes, recurring


def test_inbox_and_recurring_templates(client, monkeypatch):
    browser, workspace = client
    monkeypatch.setattr(planning_routes, "session_factory", core.session_factory)
    monkeypatch.setattr(recurring, "session_factory", core.session_factory)
    workspace_url = f"/api/v1/workspaces/{workspace}"
    project = browser.post(workspace_url + "/projects", json={"name": "Planning", "key": "PL"})
    assert project.status_code == 201
    project_url = f"/api/v1/projects/{project.json()['id']}"

    captured = browser.post(project_url + "/tasks/inbox", json={"title": "Quick capture"})
    assert captured.status_code == 201
    assert captured.json()["status"] == "inbox"
    inbox = browser.get(workspace_url + "/planning?mode=inbox")
    assert [task["title"] for task in inbox.json()["tasks"]] == ["Quick capture"]

    template = browser.post(workspace_url + "/templates", json={"name": "Maintenance", "tasks": [{"title": "Check backup"}]})
    assert template.status_code == 201
    template_id = template.json()["id"]
    schedule = browser.post(project_url + "/recurring", json={
        "template_id": template_id, "interval_days": 7, "next_due": "2026-12-01",
    })
    assert schedule.status_code == 201
    schedule_id = schedule.json()["id"]
    assert browser.delete(workspace_url + "/templates/" + template_id).status_code == 409
    assert recurring.process_one(date(2026, 12, 20))
    assert not recurring.process_one(date(2026, 12, 20))
    schedules = browser.get(project_url + "/recurring").json()
    assert schedules[0]["next_due"] == "2026-12-22"
    assert [task["title"] for task in browser.get(project_url + "/tasks").json()] == ["Quick capture", "Check backup"]

    assert browser.delete(project_url + "/recurring/" + schedule_id).status_code == 204
    assert browser.delete(workspace_url + "/templates/" + template_id).status_code == 204
