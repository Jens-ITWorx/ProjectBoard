"""PB-1403: one person can finish verified work, honestly recorded; with a second reviewer, independence holds."""
from uuid import UUID

import pytest
from test_core_api import client  # noqa: F401  (fixture)
from projectboard import core, verification_routes
from projectboard.agent_models import Agent
from projectboard.auth import identity
from projectboard.main import app
from projectboard.models import Membership


@pytest.fixture
def setup(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(verification_routes, "session_factory", core.session_factory)
    c, wid = client
    p = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Solo", "key": "SO"}).json()
    t = c.post(f"/api/v1/projects/{p['id']}/tasks", json={"title": "Betaalpagina"}).json()
    task = f"/api/v1/projects/{p['id']}/tasks/{t['id']}"
    cid = c.post(task + "/criteria", json={"description": "Werkt op mobiel"}).json()["id"]
    eid = c.post(f"{task}/criteria/{cid}/evidence", json={"kind": "manual", "reference": "Getest op Pixel 8"}).json()["id"]
    return c, wid, task, f"{task}/evidence/{eid}"


def add(wid, subject, role, agent=False):
    with core.session_factory()() as db, db.begin():
        db.add(Membership(workspace_id=UUID(wid), subject=subject, role=role))
        if agent:
            db.add(Agent(workspace_id=UUID(wid), subject=subject, permission="claim"))


def test_the_only_reviewer_may_confirm_own_evidence_with_a_note(setup):
    c, wid, task, ev = setup
    viewer = c.get(task + "/verification").json()["viewer"]
    assert viewer == {"subject": "alice", "role": "owner", "can_submit": True, "can_review": True, "can_manage": True, "solo": True, "reviewers": []}
    assert c.post(ev + "/reviews", json={"decision": "approved"}).status_code == 422  # say how you checked
    assert c.post(ev + "/reviews", json={"decision": "approved", "note": "Zelf getest op twee toestellen"}).status_code == 201
    result = c.get(task + "/verification").json()
    evidence = result["criteria"][0]["evidence"][0]
    assert result["passed"] and evidence["self_reviewed"] and evidence["reviews"][0]["self_review"]
    assert c.put(task, json={"title": "Betaalpagina", "status": "done"}).status_code == 200


def test_agents_members_and_viewers_do_not_count_as_other_reviewers(setup):
    c, wid, task, ev = setup
    add(wid, "bot", "admin", agent=True)
    add(wid, "mo", "member")
    add(wid, "vi", "viewer")
    assert c.get(task + "/verification").json()["viewer"]["solo"] is True


def test_a_second_reviewer_restores_independence(setup):
    c, wid, task, ev = setup
    add(wid, "rita", "admin")
    viewer = c.get(task + "/verification").json()["viewer"]
    assert viewer["solo"] is False and viewer["reviewers"] == ["rita"]
    assert c.post(ev + "/reviews", json={"decision": "approved", "note": "Zelf"}).status_code == 403
    app.dependency_overrides[identity] = lambda: "rita"
    # PB-1403: approving needs no motivation; rejecting does.
    assert c.post(ev + "/reviews", json={"decision": "rejected"}).status_code == 422
    assert c.post(ev + "/reviews", json={"decision": "approved"}).status_code == 201
    evidence = c.get(task + "/verification").json()["criteria"][0]["evidence"][0]
    assert evidence["decision"] == "approved" and not evidence["self_reviewed"]


def test_members_see_they_cannot_review(setup):
    c, wid, task, ev = setup
    add(wid, "mo", "member")
    app.dependency_overrides[identity] = lambda: "mo"
    viewer = c.get(task + "/verification").json()["viewer"]
    assert viewer["can_review"] is False and viewer["can_submit"] is True and viewer["reviewers"] == ["alice"]


def test_solo_owner_may_withdraw_own_approval(setup):
    c, wid, task, ev = setup
    c.post(ev + "/reviews", json={"decision": "approved", "note": "Zelf getest"})
    assert c.post(ev + "/revoke", json={"decision": "rejected", "note": "Toch fout op iOS"}).status_code == 201
    assert c.get(task + "/verification").json()["criteria"][0]["evidence"][0]["decision"] == "rejected"
