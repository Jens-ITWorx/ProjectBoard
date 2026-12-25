"""PB-1401: the member list carries readable names, so no screen has to show an OIDC subject."""
from uuid import UUID

from test_core_api import client  # noqa: F401  (fixture)
from projectboard import core, planning_routes, request_context, workspaces
from projectboard.agent_models import Agent
from projectboard.auth import identity
from projectboard.main import app
from projectboard.models import Membership


def test_members_have_names_kind_and_a_subject_fallback(client, monkeypatch):  # noqa: F811
    c, wid = client
    monkeypatch.setattr(planning_routes, "session_factory", core.session_factory)
    with core.session_factory()() as db, db.begin():
        db.query(Membership).filter_by(subject="alice").one().display_name = "Alice Peeters"
        db.add_all([
            Membership(workspace_id=UUID(wid), subject="8f2c1d9e4b7a6c5d3e2f1a0b9c8d7e6f", role="member"),
            Membership(workspace_id=UUID(wid), subject="bot-sub", role="member"),
            Agent(workspace_id=UUID(wid), subject="bot-sub", permission="claim", name="Build bot"),
            Membership(workspace_id=UUID(wid), subject="nameless-bot", role="member"),
            Agent(workspace_id=UUID(wid), subject="nameless-bot", permission="observe", name=None),
        ])
    members = c.get(f"/api/v1/workspaces/{wid}/planning-members").json()
    by_subject = {m["subject"]: m for m in members}
    assert by_subject["alice"] == {"subject": "alice", "role": "owner", "display_name": "Alice Peeters", "name": "Alice Peeters", "kind": "member"}
    # No name known yet: the subject is the fallback, and the client decides how to show an opaque one.
    assert by_subject["8f2c1d9e4b7a6c5d3e2f1a0b9c8d7e6f"]["name"] == "8f2c1d9e4b7a6c5d3e2f1a0b9c8d7e6f"
    assert by_subject["8f2c1d9e4b7a6c5d3e2f1a0b9c8d7e6f"]["display_name"] is None
    assert by_subject["bot-sub"]["name"] == "Build bot" and by_subject["bot-sub"]["kind"] == "agent"
    assert by_subject["nameless-bot"]["kind"] == "agent"
    # People first, then agents, each by name.
    assert [m["kind"] for m in members] == ["member", "member", "agent", "agent"]
    assert [m["name"] for m in members] == ["8f2c1d9e4b7a6c5d3e2f1a0b9c8d7e6f", "Alice Peeters", "Build bot", "nameless-bot"]


def test_a_new_name_from_the_token_reaches_the_member_list(client, monkeypatch):  # noqa: F811
    c, wid = client
    monkeypatch.setattr(planning_routes, "session_factory", core.session_factory)
    monkeypatch.setattr(workspaces, "session_factory", core.session_factory)
    url = f"/api/v1/workspaces/{wid}/planning-members"
    assert c.get(url).json()[0]["name"] == "alice"

    def signed_in(name):
        def override():
            request_context.remember("alice", name)
            return "alice"
        return override

    app.dependency_overrides[identity] = signed_in("Alice Peeters")
    c.post("/api/v1/me/profile")
    assert c.get(url).json()[0]["name"] == "Alice Peeters"
    # Renamed at the identity provider: the next sign-in updates the list.
    app.dependency_overrides[identity] = signed_in("Alice Janssens")
    c.post("/api/v1/me/profile")
    assert c.get(url).json()[0]["name"] == "Alice Janssens"


def test_task_table_sorts_assignees_by_name(client, monkeypatch):  # noqa: F811
    from projectboard import task_table
    c, wid = client
    for module in (planning_routes, task_table):
        monkeypatch.setattr(module, "session_factory", core.session_factory)
    with core.session_factory()() as db, db.begin():
        db.query(Membership).filter_by(subject="alice").one().display_name = "Zoë Alice"
        db.add(Membership(workspace_id=UUID(wid), subject="bob", role="member", display_name="Anna Bob"))
    p = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Sort", "key": "SO"}).json()
    base = f"/api/v1/projects/{p['id']}"
    for title, who in (("Voor alice", "alice"), ("Voor bob", "bob"), ("Voor niemand", None)):
        t = c.post(base + "/tasks", json={"title": title}).json()
        if who:
            assert c.put(f"{base}/tasks/{t['id']}/plan", json={"assignee": who}).status_code == 200
    rows = c.get(base + "/task-table?sort=assignee&direction=asc").json()["tasks"]
    # By subject alice would come first; by the names people see, Anna Bob does. Unassigned stays last.
    assert [r["title"] for r in rows] == ["Voor bob", "Voor alice", "Voor niemand"]
    rows = c.get(base + "/task-table?sort=assignee&direction=desc").json()["tasks"]
    assert [r["title"] for r in rows] == ["Voor alice", "Voor bob", "Voor niemand"]


def test_a_task_and_its_plan_are_created_in_one_request(client, monkeypatch):  # noqa: F811
    """PB-1404: quick add sends one request; a bad assignee creates nothing."""
    c, wid = client
    monkeypatch.setattr(planning_routes, "session_factory", core.session_factory)
    p = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Quick", "key": "QA"}).json()
    base = f"/api/v1/projects/{p['id']}"
    t = c.post(base + "/tasks", json={"title": "Release", "priority": "high", "assignee": "alice", "due_date": "2026-12-19"})
    assert t.status_code == 201
    plan = c.get(f"{base}/tasks/{t.json()['id']}/plan").json()
    assert plan["assignee"] == "alice" and plan["due_date"] == "2026-12-19"
    bad = c.post(base + "/tasks", json={"title": "Niet aanmaken", "assignee": "piet"})
    assert bad.status_code == 422 and bad.json()["detail"] == "Assignee is not a member of this workspace"
    assert [x["title"] for x in c.get(base + "/tasks").json()] == ["Release"]
