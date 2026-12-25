"""PB-1302: activity, agent events and integration events read without ids."""
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4
from test_core_api import client  # noqa: F401  (fixture)
from projectboard import agent_routes, core, integration_routes, request_context, ux_routes, workspaces
from projectboard.main import app
from projectboard.auth import identity
from projectboard.agent_models import Agent, AgentEvent
from projectboard.context_changes import ContextChange
from projectboard.integration_models import Integration, IntegrationEvent
from projectboard.models import Membership
from projectboard.verification_models import Criterion, Evidence

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def project(c, wid, key="RA"):
    return c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Readable", "key": key}).json()


def test_profile_takes_the_name_from_the_token(client):  # noqa: F811
    c, wid = client

    def signed_in():  # what auth.identity does after verifying a token with a preferred_username claim
        request_context.remember("alice", "Alice Peeters")
        return "alice"

    app.dependency_overrides[identity] = signed_in
    # A body cannot set the name: only the verified claims count.
    r = c.post("/api/v1/me/profile", json={"display_name": "Admin"})
    assert r.json() == {"subject": "alice", "display_name": "Alice Peeters"}
    with core.session_factory()() as db:
        assert db.query(Membership).filter_by(subject="alice").one().display_name == "Alice Peeters"
    app.dependency_overrides[identity] = lambda: "alice"
    assert c.post("/api/v1/me/profile").json()["display_name"] is None  # no name claim: nothing changes
    with core.session_factory()() as db:
        assert db.query(Membership).filter_by(subject="alice").one().display_name == "Alice Peeters"


def test_activity_names_actor_task_and_changes(client, monkeypatch):  # noqa: F811
    c, wid = client
    monkeypatch.setattr(ux_routes, "session_factory", core.session_factory)
    p = project(c, wid)
    t = c.post(f"/api/v1/projects/{p['id']}/tasks", json={"title": "Login fix"}).json()
    pid, tid = UUID(p["id"]), t["id"]
    with core.session_factory()() as db, db.begin():
        db.query(Membership).filter_by(subject="alice").one().display_name = "Alice Peeters"
        db.add(Agent(workspace_id=UUID(wid), subject="bot-sub", permission="claim", name="Build bot"))
        crit = Criterion(task_id=UUID(tid), description="Login works")
        db.add(crit)
        db.flush()
        ev = Evidence(criterion_id=crit.id, kind="ci", reference="run 7", submitted_by="bot-sub", created_at=NOW)
        db.add(ev)
        db.flush()
        base = {"id": tid, "project_id": p["id"], "number": 1, "title": "Login fix", "status": "backlog", "priority": "normal", "description": "x", "board_position": 1}
        rows = [
            ("task", "INSERT", base, "alice"),
            ("task", "UPDATE", {**base, "status": "done", "priority": "high", "description": "longer", "board_position": 9}, "alice"),
            ("task_plan", "INSERT", {"task_id": tid, "assignee": None}, "alice"),
            ("task_plan", "UPDATE", {"task_id": tid, "assignee": "alice"}, "alice"),
            ("verification_evidence", "INSERT", {"id": str(ev.id), "criterion_id": str(crit.id), "kind": "ci", "reference": "run 7"}, "bot-sub"),
            ("verification_review", "INSERT", {"id": str(uuid4()), "evidence_id": str(ev.id), "decision": "approved", "note": "Fine"}, "alice"),
            ("milestone", "INSERT", {"id": str(uuid4()), "project_id": p["id"], "name": "Beta"}, None),
            ("task", "DELETE", {**base, "id": str(uuid4()), "number": 7, "title": "Old idea"}, "ghost-sub"),
        ]
        for i, (entity, op, record, actor) in enumerate(rows):
            # Twenty minutes apart, so PB-1407 does not merge them into one entry.
            db.add(ContextChange(seq=1000 + i, project_id=pid, entity=entity, operation=op, record=record, actor=actor, recorded_at=NOW + timedelta(minutes=20 * i)))
    events = {e["seq"]: e for e in c.get(f"/api/v1/projects/{p['id']}/activity").json()["events"]}
    by = sorted(events.values(), key=lambda e: e["seq"])
    created, updated, plan_new, plan_set, evidence, review, milestone, deleted = by[-8:]
    assert created["actor"] == {"subject": "alice", "name": "Alice Peeters", "kind": "member"}
    assert created["task"] == {"id": tid, "key": "RA-0001", "title": "Login fix", "exists": True} and created["operation"] == "insert"
    assert updated["changes"] == [{"field": "description"}, {"field": "priority", "from": "normal", "to": "high"}, {"field": "status", "from": "backlog", "to": "done"}]
    assert plan_set["changes"] == [{"field": "assignee", "from": None, "to": "Alice Peeters"}] and plan_set["task"]["key"] == "RA-0001"
    assert evidence["actor"]["name"] == "Build bot" and evidence["actor"]["kind"] == "agent" and evidence["task"]["key"] == "RA-0001"
    assert evidence["label"] == "run 7" and evidence["detail"] == {"kind": "ci"}
    assert review["task"]["key"] == "RA-0001" and review["detail"] == {"decision": "approved"}
    assert all(not e["quiet"] for e in by[-8:])
    assert milestone["actor"] is None and milestone["label"] == "Beta" and milestone["task"] is None
    assert deleted["task"]["key"] == "RA-0007" and deleted["task"]["exists"] is False and deleted["actor"]["kind"] == "unknown"
    # One task's history includes rows that point at it.
    history = c.get(f"/api/v1/projects/{p['id']}/activity", params={"task": tid}).json()["events"]
    assert {e["entity"] for e in history} >= {"task", "task_plan"}


def test_agent_events_and_accepted_tasks_are_readable(client, monkeypatch):  # noqa: F811
    c, wid = client
    for module in (agent_routes, integration_routes):
        monkeypatch.setattr(module, "session_factory", core.session_factory)
    p = project(c, wid, "AG")
    t = c.post(f"/api/v1/projects/{p['id']}/tasks", json={"title": "Deploy"}).json()
    assert c.put(f"/api/v1/workspaces/{wid}/agents", json={"subject": "bot-sub", "permission": "claim", "name": "Build bot"}).json()["name"] == "Build bot"
    assert c.put(f"/api/v1/workspaces/{wid}/agents", json={"subject": "bot-sub", "permission": "read"}).json()["name"] == "Build bot"
    assert c.get(f"/api/v1/workspaces/{wid}/agents").json()[0] == {"id": c.get(f"/api/v1/workspaces/{wid}/agents").json()[0]["id"], "subject": "bot-sub", "name": "Build bot", "permission": "read", "project_ids": None, "task_mode": "all"}
    with core.session_factory()() as db, db.begin():
        agent = db.query(Agent).filter_by(subject="bot-sub").one()
        db.add(AgentEvent(project_id=UUID(p["id"]), agent_id=agent.id, task_id=UUID(t["id"]), action="claim", note="Picked up", created_at=NOW))
        i = Integration(project_id=UUID(p["id"]), source="repopulse", enabled=True)
        db.add(i)
        db.flush()
        db.add(IntegrationEvent(integration_id=i.id, external_id="x1", kind="finding", payload={"external_id": "x1", "kind": "finding", "title": "CVE", "summary": "", "reference": "", "accepted_task_id": t["id"]}, state="processed", received_at=NOW, next_attempt=NOW))
    event = c.get(f"/api/v1/projects/{p['id']}/agent-events").json()[0]
    assert event["agent"] == {"subject": "bot-sub", "name": "Build bot"} and event["task"]["key"] == "AG-0001"
    accepted = c.get(f"/api/v1/projects/{p['id']}/integration-events").json()["events"][0]["accepted_task"]
    assert accepted["key"] == "AG-0001" and accepted["title"] == "Deploy"


def test_bookkeeping_only_updates_are_quiet(client, monkeypatch):  # noqa: F811
    c, wid = client
    monkeypatch.setattr(ux_routes, "session_factory", core.session_factory)
    p = project(c, wid, "QT")
    pid = UUID(p["id"])
    snap = {"id": p["id"], "key": "QT", "name": "Readable", "next_task_number": 1}
    with core.session_factory()() as db, db.begin():
        db.add(ContextChange(seq=2000, project_id=pid, entity="project", operation="INSERT", record=snap, actor="alice", recorded_at=NOW))
        db.add(ContextChange(seq=2001, project_id=pid, entity="project", operation="UPDATE", record={**snap, "next_task_number": 2}, actor="alice", recorded_at=NOW))
        db.add(ContextChange(seq=2002, project_id=pid, entity="project", operation="UPDATE", record={**snap, "next_task_number": 2, "name": "Renamed"}, actor="alice", recorded_at=NOW))
    events = {e["seq"]: e for e in c.get(f"/api/v1/projects/{p['id']}/activity").json()["events"]}
    assert 2001 not in events  # PB-1407: quiet bookkeeping rows are left out of the list
    assert events[2002]["quiet"] is False and events[2002]["changes"] == [{"field": "name", "from": "Readable", "to": "Renamed"}]
