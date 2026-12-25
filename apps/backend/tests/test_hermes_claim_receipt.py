"""Claim response loss must not consume an attempt or strand an otherwise active lease."""
from uuid import UUID, uuid4

import httpx

from test_core_api import client  # noqa: F401
from test_hermes_flow import setup, grant, hermes, human, expire
from projectboard import core, mcp_server
from projectboard.agent_models import AgentEvent, Lease
from projectboard.core_models import Task
from sqlalchemy import select


def test_bridge_recovers_a_claim_committed_before_response_loss(client, monkeypatch):
    monkeypatch.setenv("HERMES_TYPED_HANDOFF_REQUIRED", "false")  # the older protocol, still available when switched off
    c, ws, (pid,) = setup(client, monkeypatch)
    grant(c, ws, [pid])
    base = "/api/v1/projects/" + pid + "/tasks"
    tid = c.post(base, json={"title": "Recover committed claim", "status": "ready"}).json()["id"]
    hermes()
    calls, receipts = [], []

    def upstream(method, path, body=None, lease_token=None):
        calls.append(dict(body))
        response = c.request(method, "/api/v1" + path, json=body)
        response.raise_for_status()
        receipts.append(response.json())
        if len(receipts) == 1:
            # The actual API transaction has committed before the transport loses its response.
            raise httpx.ReadTimeout("Lost claim response")
        return receipts[-1]

    monkeypatch.setattr(mcp_server, "request", upstream)
    recovered = mcp_server.claim_task(pid, tid, seconds=900)
    assert len(calls) == 2 and calls[0] == calls[1]
    assert recovered == receipts[0] == receipts[1]
    assert recovered["token"] == calls[0]["token"]
    with core.session_factory()() as db:
        events = list(db.scalars(select(AgentEvent).where(AgentEvent.task_id == UUID(tid))))
        assert [event.action for event in events] == ["claim"]
    result = c.post(base+"/"+tid+"/lease/handoff", json={"token": recovered["token"], "note": "Recorded result"})
    assert result.status_code == 200


def test_claim_replay_does_not_replace_or_renew_a_lease(client, monkeypatch):
    c, ws, (pid,) = setup(client, monkeypatch)
    grant(c, ws, [pid])
    base = "/api/v1/projects/" + pid + "/tasks"
    tid = c.post(base, json={"title": "Recovery fence", "status": "ready"}).json()["id"]
    path = base + "/" + tid + "/lease/claim"
    hermes()
    token = str(uuid4())
    first = c.post(path, json={"token": token, "seconds": 900}).json()
    assert first["token"] == token
    assert c.post(path, json={"token": token, "seconds": 1800}).json() == first
    assert c.post(path, json={"token": str(uuid4())}).status_code == 409
    expire(tid)
    assert c.post(path, json={"token": token}).status_code == 409
    with core.session_factory()() as db:
        assert db.get(Lease, UUID(tid)).token == UUID(token)
        assert len(list(db.scalars(select(AgentEvent).where(AgentEvent.task_id == UUID(tid),
                                                           AgentEvent.action == "claim")))) == 1
    assert c.post(path, json={}).status_code == 200


def test_replay_releases_a_claim_if_task_changed(client, monkeypatch):
    c, ws, (pid,) = setup(client, monkeypatch)
    grant(c, ws, [pid])
    base = "/api/v1/projects/" + pid + "/tasks"
    tid = c.post(base, json={"title": "New instructions", "status": "ready"}).json()["id"]
    path = base + "/" + tid + "/lease/claim"
    hermes()
    token = str(uuid4())
    assert c.post(path, json={"token": token}).status_code == 200
    human()
    with core.session_factory()() as db, db.begin():
        db.get(Task, UUID(tid)).priority = "high"
    hermes()
    result = c.post(path, json={"token": token})
    assert (result.status_code, result.json()["detail"]) == (409, "Task changed since claim")
    with core.session_factory()() as db:
        assert db.get(Lease, UUID(tid)) is None
        actions = list(db.scalars(select(AgentEvent.action).where(AgentEvent.task_id == UUID(tid))))
        assert actions.count("claim") == 1 and actions.count("changed") == 1
    assert c.post(path, json={}).status_code == 200


def test_bridge_does_not_retry_a_conflict(monkeypatch):
    calls = []

    def upstream(method, path, body=None, lease_token=None):
        calls.append(body)
        raise RuntimeError("ProjectBoard request failed (409)")

    monkeypatch.setattr(mcp_server, "request", upstream)
    import pytest
    with pytest.raises(RuntimeError, match="409"):
        mcp_server.claim_task(uuid4(), uuid4())
    assert len(calls) == 1
