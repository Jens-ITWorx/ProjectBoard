"""PB-1301: the project review queue and the commit picker behind verification."""
from uuid import UUID
from test_core_api import client  # noqa: F401  (fixture)
from projectboard import core, repository_routes, verification_routes
from projectboard.main import app
from projectboard.auth import identity
from projectboard.models import Membership
from projectboard.activity_models import RepositoryActivity
from projectboard.repository_models import ProjectRepository, Repository


def test_review_queue_lists_unreviewed_evidence(client, monkeypatch):  # noqa: F811
    c, wid = client
    monkeypatch.setattr(verification_routes, "session_factory", core.session_factory)
    p = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Q", "key": "RQ"}).json()
    base = f"/api/v1/projects/{p['id']}"
    def evidence(title, ref):
        t = c.post(base + "/tasks", json={"title": title}).json()
        task = f"{base}/tasks/{t['id']}"
        cid = c.post(task + "/criteria", json={"description": f"{title} works"}).json()["id"]
        eid = c.post(f"{task}/criteria/{cid}/evidence", json={"kind": "ci", "reference": ref}).json()["id"]
        return t, task, cid, eid
    a, a_task, _, a_ev = evidence("Login", "run 1")
    b, b_task, b_cid, b_ev = evidence("Logout", "run 2")
    _, c_task, _, _ = evidence("Revised away", "run 3")
    c.post(c_task + "/criteria/" + c.get(c_task + "/verification").json()["criteria"][0]["id"] + "/revision", json={"description": "New"})

    queue = c.get(base + "/review-queue").json()
    assert [(x["task_key"], x["reference"]) for x in queue] == [("RQ-0001", "run 1"), ("RQ-0002", "run 2")]
    assert queue[0]["criterion"] == "Login works" and queue[0]["submitted_by"] == "alice"
    assert all(x["can_review"] for x in queue)  # PB-1403: alice is the only possible reviewer, so she may

    with core.session_factory()() as db, db.begin():
        db.add(Membership(workspace_id=UUID(wid), subject="rita", role="admin"))
        db.add(Membership(workspace_id=UUID(wid), subject="vic", role="viewer"))
    assert not any(x["can_review"] for x in c.get(base + "/review-queue").json())  # alice submitted them; rita can review
    app.dependency_overrides[identity] = lambda: "vic"
    assert not any(x["can_review"] for x in c.get(base + "/review-queue").json())
    app.dependency_overrides[identity] = lambda: "rita"
    try:
        assert all(x["can_review"] for x in c.get(base + "/review-queue").json())
        assert c.post(f"{a_task}/evidence/{a_ev}/reviews", json={"decision": "rejected", "note": "Flaky"}).status_code == 201
        assert [x["reference"] for x in c.get(base + "/review-queue").json()] == ["run 2"]
    finally:
        app.dependency_overrides[identity] = lambda: "alice"
    c.put(b_task, json={"title": "Logout", "status": "cancelled"})
    assert c.get(base + "/review-queue").json() == []


def test_commit_picker_searches_linked_repository(client, monkeypatch):  # noqa: F811
    c, wid = client
    monkeypatch.setattr(repository_routes, "session_factory", core.session_factory)
    p = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "C", "key": "CM"}).json()
    with core.session_factory()() as db, db.begin():
        linked = Repository(workspace_id=UUID(wid), provider="gitea", instance="https://git.test", external_id="1", full_name="org/app", default_branch="main", private=False)
        other = Repository(workspace_id=UUID(wid), provider="gitea", instance="https://git.test", external_id="2", full_name="org/other", default_branch="main", private=False)
        db.add_all([linked, other])
        db.flush()
        db.add(ProjectRepository(project_id=UUID(p["id"]), repository_id=linked.id))
        db.add_all([
            RepositoryActivity(repository_id=linked.id, kind="commits", external_id="a" * 40, title="Fix login redirect\n\nLong body", state=""),
            RepositoryActivity(repository_id=linked.id, kind="commits", external_id="b" * 40, title="Add 100% coverage", state=""),
            RepositoryActivity(repository_id=linked.id, kind="pulls", external_id="7", title="Fix login PR", state="open"),
        ])
        linked_id, other_id = linked.id, other.id
    url = f"/api/v1/projects/{p['id']}/repositories/{linked_id}/commits"
    assert c.get(url).json() == [{"sha": "b" * 40, "message": "Add 100% coverage"}, {"sha": "a" * 40, "message": "Fix login redirect"}]
    assert [x["sha"] for x in c.get(url, params={"q": "login"}).json()] == ["a" * 40]
    assert [x["sha"] for x in c.get(url, params={"q": "bbbb"}).json()] == ["b" * 40]
    assert [x["sha"] for x in c.get(url, params={"q": "%"}).json()] == ["b" * 40]
    assert c.get(f"/api/v1/projects/{p['id']}/repositories/{other_id}/commits").status_code == 404
