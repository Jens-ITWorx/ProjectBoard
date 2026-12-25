"""PB-2106: every answer of the API has a schema, and the tests compare real answers with it."""
import hashlib
import hmac
from datetime import datetime, timezone
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from pydantic import BaseModel
from sqlalchemy import select
from starlette.testclient import TestClient

from api_contract import check
from projectboard import agent_routes, core, integration_routes, integration_sync, repository_routes, ux_routes
from projectboard.activity_models import RepositoryActivity
from projectboard.agent_models import Agent
from projectboard.context_changes import ContextChange
from projectboard.integration_models import IntegrationEvent
from projectboard.main import app
from projectboard.repository_models import ProjectRepository, Repository
from projectboard.responses import left_out, returns
from projectboard.worker_inputs import EventInput
from test_core_api import client  # noqa: F401  (fixture)

NOW = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)


def says_nothing(schema, components):
    """True for a schema that leaves the content open: empty, or a list or object of anything."""
    if "$ref" in schema:
        return says_nothing(components[schema["$ref"].rpartition("/")[2]], components)
    options = schema.get("anyOf") or schema.get("oneOf")
    if options:
        return any(says_nothing(option, components) for option in options)
    if schema.get("type") == "array":
        return says_nothing(schema.get("items") or {}, components)
    if schema.get("type") == "object":
        return not schema.get("properties")
    return "type" not in schema and "enum" not in schema and "const" not in schema


def test_every_answer_has_a_schema():
    api = app.openapi()
    components = api["components"]["schemas"]
    answers = [(f"{method.upper()} {path} {status}", response["content"]["application/json"].get("schema") or {})
               for path, operations in api["paths"].items() for method, operation in operations.items()
               for status, response in operation["responses"].items()
               if status.startswith("2") and "application/json" in response.get("content", {})]
    assert len(answers) >= 114
    assert [name for name, schema in answers if says_nothing(schema, components)] == []


class Row(BaseModel):
    id: int
    note: str = left_out()


sample = FastAPI()


@sample.get("/documented", responses=returns(list[Row]))
def documented(answer: str):
    return {"exact": [{"id": 1}, {"id": 2, "note": "x"}], "extra": [{"id": 1, "secret": True}],
            "text": [{"id": "1"}], "null": [{"id": 1, "note": None}], "missing": [{}]}[answer]


@sample.get("/forgotten", status_code=201, responses=returns(Row))
def forgotten():
    return {"id": 1}


def answer(url):
    response = TestClient(sample).get(url)
    check(sample, "get", response)
    return response


def test_an_answer_that_differs_from_its_model_fails_the_test():
    assert answer("/documented?answer=exact").json() == [{"id": 1}, {"id": 2, "note": "x"}]
    for wrong in ("extra", "text", "null", "missing"):
        with pytest.raises(AssertionError, match="does not match its documented model"):
            answer(f"/documented?answer={wrong}")
    with pytest.raises(AssertionError, match="has no documented model"):
        answer("/forgotten")


def test_documentation_changes_nothing_at_run_time():
    # Neither filtered nor refused: what the route returns is what the client gets.
    response = TestClient(sample).get("/documented?answer=extra")
    assert (response.status_code, response.json()) == (200, [{"id": 1, "secret": True}])


def test_the_test_client_checks_the_real_api(monkeypatch):
    api = TestClient(app)
    assert api.get("/health/live").json() == {"status": "ok"}
    changed = httpx.Response(200, json={"status": "fine"}, request=httpx.Request("GET", "http://testserver/health/live"))
    monkeypatch.setattr("conftest.send_request", lambda *_args, **_options: changed)
    with pytest.raises(AssertionError, match="GET /health/live"):
        api.get("/health/live")


def test_a_field_that_can_be_left_out_is_optional_and_not_null():
    schema = sample.openapi()["components"]["schemas"]["Row"]
    assert schema["required"] == ["id"]
    assert schema["properties"]["note"] == {"title": "Note", "type": "string"}


# The client compares every answer below with its model; the assertions only make sure that the interesting case occurred.

def new_project(client, monkeypatch, *modules):  # noqa: F811
    for module in modules:
        monkeypatch.setattr(module, "session_factory", core.session_factory)
    c, wid = client
    return c, wid, c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Contract", "key": "CT"}).json()["id"]


def test_answers_of_an_integration(client, monkeypatch):  # noqa: F811
    c, _, pid = new_project(client, monkeypatch, integration_routes, integration_sync)
    base = f"/api/v1/projects/{pid}"
    iid = c.put(base + "/integrations/repopulse", json={}).json()["id"]
    monkeypatch.setenv("PROJECTBOARD_INTEGRATION_SECRET_" + UUID(iid).hex.upper(), "s" * 32)
    body = EventInput(external_id="f1", kind="finding", title="Old image").model_dump_json().encode()
    signed = {"X-ProjectBoard-Signature": hmac.new(b"s" * 32, iid.encode() + b"." + body, hashlib.sha256).hexdigest()}
    for duplicate in (False, True):
        sent = c.post(f"/api/v1/integrations/{iid}/events", content=body, headers=signed)
        assert (sent.status_code, sent.json()) == (202, {"accepted": True, "duplicate": duplicate})
    found = [("f2", "finding", EventInput(external_id="f2", kind="finding", title="From a sync").model_dump_json().encode())]
    monkeypatch.setattr(integration_sync, "fetch", lambda *_args, **_options: found)
    assert c.post(f"{base}/integrations/{iid}/sync").json() == {"accepted": 1}
    assert c.get(base + "/integration-sync-history").json()["runs"][0]["state"] == "success"

    def set_state(external_id, state):
        with core.session_factory()() as db, db.begin():
            row = db.scalar(select(IntegrationEvent).where(IntegrationEvent.external_id == external_id))
            row.state = state
            return str(row.id)
    assert c.post(f"{base}/integration-events/{set_state('f1', 'failed')}/replay").json()["state"] == "pending"
    task = c.post(f"{base}/integration-events/{set_state('f2', 'processed')}/accept-proposal")
    assert (task.status_code, task.json()["status"]) == (201, "inbox")
    listed = {e["payload"]["external_id"]: e for e in c.get(base + "/integration-events").json()["events"]}
    assert listed["f1"]["accepted_task"] is None and listed["f2"]["accepted_task"]["id"] == task.json()["id"]
    assert listed["f2"]["payload"]["accepted_by"] == "alice"
    assert c.get(base + "/integration-health").json()[0]["last_sync"]["accepted"] == 1


def test_answers_about_read_marks_and_changes(client, monkeypatch):  # noqa: F811
    c, wid, pid = new_project(client, monkeypatch, ux_routes, agent_routes)
    base = f"/api/v1/projects/{pid}"
    task = c.post(base + "/tasks", json={"title": "Read me"}).json()
    factory = core.session_factory()
    # GREATEST is a PostgreSQL function; SQLite calls it max.
    factory.kw["bind"].raw_connection().driver_connection.create_function("greatest", -1, max)
    with factory() as db, db.begin():
        for seq in (1, 2, 3):
            db.add(ContextChange(seq=seq, project_id=UUID(pid), entity="milestone", operation="INSERT", actor="bob",
                                 record={"id": task["id"], "name": f"M{seq}"}, recorded_at=NOW))
        db.add(Agent(workspace_id=UUID(wid), subject="alice", permission="read"))
    assert c.get(base + "/notifications").json()["unread"] == 3
    assert c.post(base + "/notifications/1/read").json() == {"read": True}
    assert c.post(base + "/notifications/read-items", json={"seqs": [1, 2, 99]}).json() == {"read": 2}
    assert [e["unread"] for e in c.get(base + "/activity").json()["events"]] == [True, False, False]
    assert c.post(base + "/notifications/read").json() == {"seen_seq": 3}
    changes = c.get(base + "/context-changes?after=1&limit=1").json()
    assert (changes["cursor"], changes["has_more"], changes["changes"][0]["record"]["name"]) == (2, True, "M2")


def test_answers_about_repository_activity(client, monkeypatch):  # noqa: F811
    c, wid, pid = new_project(client, monkeypatch, repository_routes)
    task = c.post(f"/api/v1/projects/{pid}/tasks", json={"title": "Named in a commit"}).json()
    with core.session_factory()() as db, db.begin():
        repository = Repository(workspace_id=UUID(wid), provider="gitea", instance="https://git.test", external_id="1",
                                full_name="team/app", default_branch="main", private=True)
        db.add(repository)
        db.flush()
        db.add(ProjectRepository(project_id=UUID(pid), repository_id=repository.id))
        db.add(RepositoryActivity(repository_id=repository.id, kind="commits", external_id="a" * 40,
                                  title="CT-0001 Fix", state="recorded"))
    assert c.get(f"/api/v1/projects/{pid}/repository-activity").json()[0]["task_ids"] == [task["id"]]
