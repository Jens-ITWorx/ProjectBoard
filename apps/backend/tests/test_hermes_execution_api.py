"""End-to-end at the real API boundary: Hermes -> separate executor -> independent review.

Provider attestation is mocked here; real Git candidate construction and process
receipt hashing are separately tested against disposable Git fixtures.
"""
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select
from test_core_api import client  # noqa: F401
from test_hermes_flow import setup, grant, human, hermes
from projectboard import auth, core, execution_routes
from projectboard.agent_models import Agent
from projectboard.execution_models import HermesExecution
from projectboard.repository_models import ProjectRepository, Repository

BASE = "a" * 40
SOURCE = "b" * 40
CANDIDATE = "c" * 40
DIGEST = "d" * 64
INSTANCE = "https://git.test"


def fixture(client, monkeypatch, keys=("FLOW",)):
    c, ws, pids = setup(client, monkeypatch, keys)
    pid = pids[0]
    grant(c, ws, [pid])
    monkeypatch.setattr(execution_routes, "session_factory", core.session_factory)
    monkeypatch.setenv("OIDC_DELEGATED_CLIENTS", '{"client":"hermes","execute-client":"executor"}')
    assert c.put(ws+"/agents", json={"subject": "executor:worker", "permission": "claim",
                                    "project_ids": [pid]}).status_code == 200
    base = "/api/v1/projects/"+pid+"/tasks"
    tid = c.post(base, json={"title": "Build actual change", "status": "ready"}).json()["id"]
    path = base+"/"+tid
    criterion = c.post(path+"/criteria", json={"description": "Regression passed"}).json()["id"]
    with core.session_factory()() as db, db.begin():
        repo = Repository(workspace_id=UUID(ws.rsplit("/", 1)[1]), provider="gitea", instance=INSTANCE,
                          external_id="27", full_name="team/app", default_branch="main", private=True)
        db.add(repo)
        db.flush()
        db.add(ProjectRepository(project_id=UUID(pid), repository_id=repo.id))
    as_hermes(monkeypatch)
    token = c.post(path+"/lease/claim", json={}).json()["token"]
    return c, ws, pids, tid, path, criterion, token


def as_hermes(monkeypatch):
    hermes()
    monkeypatch.setattr(auth, "verify", lambda *args: {"sub": "svc", "aud": "client"})


def as_executor(monkeypatch):
    hermes()
    monkeypatch.setattr(auth, "verify", lambda *args: {"sub": "worker", "aud": "execute-client"})


def request_spec(mode="implementation"):
    return {"request_id": str(uuid4()), "mode": mode, "repository": "team/app", "instance": INSTANCE,
            "base_sha": BASE, "source_sha": SOURCE if mode == "existing_patch" else None,
            "patch": "" if mode == "existing_patch" else "diff --git a/app.py b/app.py\n"}


def enqueue(c, path, token, body):
    response = c.post(path+"/execution/request", headers={"X-Task-Lease": token}, json=body)
    response.raise_for_status()
    return response.json()


def claim_body():
    return {"token": str(uuid4()), "seconds": 900, "policy_revision": 9}


def make_receipt(job, claim):
    return {"token": claim["token"], "scope_digest": job["scope_digest"], "candidate_sha": CANDIDATE,
            "disposition": "candidate", "branch": job["branch"],
            "checks": [{"name": "regression", "exit_code": 0, "stdout_sha256": DIGEST,
                        "stderr_sha256": DIGEST, "duration_ms": 10}]}


def test_complete_task_through_independent_execution_and_review(client, monkeypatch):
    c, ws, (pid,), tid, path, criterion, token = fixture(client, monkeypatch)
    spec = request_spec()
    job = enqueue(c, path, token, spec)
    assert job["state"] == "queued" and job["receipt"] is None
    assert enqueue(c, path, token, spec)["id"] == job["id"]  # lost request response, one durable job
    assert c.get(ws+"/agent-queue").json()["tasks"] == []
    assert c.post(path+"/lease/claim", json={}).status_code == 409
    human()
    assert c.put(path, json={"status": "verification"}).status_code == 409
    assert c.put(path, json={"status": "done"}).status_code == 409
    assert c.get(path).json()["status"] == "in_progress"
    assert c.get(path+"/details").json()["readiness"]["can_finish"] is False
    assert c.get(path+"/verification").json()["execution"]["state"] == "queued"

    as_executor(monkeypatch)
    assert c.get(path).status_code == 403
    listed = c.get(ws+"/execution/queue").json()["jobs"]
    assert [row["id"] for row in listed] == [job["id"]]
    catalog = c.get(ws+"/execution/catalog").json()["repositories"]
    assert [(row["repository_id"], row["repository"]) for row in catalog] == [(job["repository_id"], "team/app")]
    assert "spec" not in listed[0] and "token" not in listed[0]
    execution = path+"/execution/"+job["id"]
    claim = claim_body()
    claimed = c.post(execution+"/claim", json=claim).json()
    assert claimed["spec"]["mode"] == "implementation"
    assert c.post(execution+"/claim", json=claim).json()["attempts"] == 1
    assert c.post(execution+"/claim", json=claim_body()).status_code == 409
    assert c.post(execution+"/heartbeat", json=claim).status_code == 200
    receipt = make_receipt(claimed, claim)
    assert c.post(execution+"/complete", json={**receipt, "scope_digest": "f"*64}).status_code == 409
    monkeypatch.setattr(execution_routes, "provider_evidence",
                        lambda target, sha, branch, check_ci=False: {"commit": {"sha": sha, "kind": "commit"}, "ci": None})
    done = c.post(execution+"/complete", json=receipt)
    done.raise_for_status()
    assert done.json()["state"] == "validated"
    assert c.post(execution+"/complete", json=receipt).json() == done.json()
    assert c.get(ws+"/execution/queue").json()["jobs"] == []

    as_hermes(monkeypatch)
    assert c.get(ws+"/agent-queue").json()["tasks"][0]["id"] == tid
    renewed = c.post(path+"/lease/claim", json={}).json()["token"]
    work_pack = c.get(path+"/agent-work-pack").json()
    assert work_pack["execution"]["receipt"]["candidate_sha"] == CANDIDATE
    assert c.post(path+"/lease/handoff", json={"token": renewed, "note": "Tests passed"}).status_code == 409
    assert c.post(path+"/criteria/"+criterion+"/evidence", headers={"X-Task-Lease": renewed},
                  json={"kind": "test", "reference": "I ran tests"}).status_code == 422
    evidence = c.post(path+"/criteria/"+criterion+"/evidence", headers={"X-Task-Lease": renewed},
                      json={"kind": "test", "reference": f"execution:{job['id']}@{CANDIDATE}"}).json()
    finish = {"token": renewed, "outcome": "review", "note": "Checked exact tested candidate",
              "job_id": job["id"], "candidate_sha": CANDIDATE, "recommendation": "merge_recommended"}
    assert c.post(path+"/execution/finish", json=finish).status_code == 409  # no confirmed CI
    assert c.post(path+"/execution/finish", json={**finish, "recommendation": "review_ready"}).status_code == 200
    human()
    assert c.get(path).json()["status"] == "verification"
    assert c.put(path, json={"status": "done"}).status_code == 409  # human criterion review still required
    assert c.post(path+"/evidence/"+evidence["id"]+"/reviews", json={"decision": "approved"}).status_code == 201
    assert c.put(path, json={"status": "done"}).status_code == 200


def validated_review_fixture(client, monkeypatch):
    c, ws, (pid,), tid, path, _, token = fixture(client, monkeypatch)
    job = enqueue(c, path, token, request_spec())
    as_executor(monkeypatch)
    execution = path+"/execution/"+job["id"]
    claim = claim_body()
    claimed = c.post(execution+"/claim", json=claim).json()
    monkeypatch.setattr(execution_routes, "provider_evidence",
                        lambda target, sha, branch, check_ci=False: {"commit": {"sha": sha, "kind": "commit"}, "ci": None})
    response = c.post(execution+"/complete", json=make_receipt(claimed, claim))
    response.raise_for_status()
    return c, ws, tid, path, job, response.json()["receipt"]


def test_new_comment_after_review_claim_releases_lease_without_rebuilding(client, monkeypatch):
    c, ws, tid, path, job, receipt = validated_review_fixture(client, monkeypatch)
    as_hermes(monkeypatch)
    token = c.post(path+"/lease/claim", json={}).json()["token"]
    # A member writes a new instruction through the real comment API during review.
    human()
    assert c.post(path+"/comments", json={"body": "Consider the new instruction before recommending"}).status_code == 201
    as_hermes(monkeypatch)
    finish = {"token": token, "outcome": "review", "note": "Review before new comment",
              "job_id": job["id"], "candidate_sha": CANDIDATE, "recommendation": "review_ready"}
    assert c.post(path+"/execution/finish", json=finish).status_code == 409
    unchanged = c.get(path+"/execution/status").json()["execution"]
    assert unchanged["state"] == "validated" and unchanged["receipt"] == receipt
    assert unchanged["review_decision"] is None
    human()
    assert c.get(path).json()["status"] == "in_progress"
    as_hermes(monkeypatch)
    renewed = c.post(path+"/lease/claim", json={}).json()["token"]
    assert renewed != token
    work_pack = c.get(path+"/agent-work-pack").json()
    assert any("Consider the new instruction" in comment["body"] for comment in work_pack["comments"])
    assert c.post(path+"/execution/finish", json={**finish, "token": renewed,
                  "note": "Read updated comment and reviewed same receipt"}).status_code == 200
    human()
    assert c.get(path).json()["status"] == "verification"


def test_changed_validated_context_marks_stale_and_permits_new_execution(client, monkeypatch):
    c, ws, tid, path, job, receipt = validated_review_fixture(client, monkeypatch)
    human()
    assert c.put(path, json={"title": "Changed requirement after execution"}).status_code == 200
    as_hermes(monkeypatch)
    token = c.post(path+"/lease/claim", json={}).json()["token"]
    finish = {"token": token, "outcome": "review", "note": "Old result is stale", "job_id": job["id"],
              "candidate_sha": CANDIDATE, "recommendation": "review_ready"}
    # A wrong candidate must not mutate the real receipt or release a valid claim.
    assert c.post(path+"/execution/finish", json={**finish, "candidate_sha": "f"*40}).status_code == 409
    assert c.get(path+"/execution/status").json()["execution"]["state"] == "validated"
    assert c.post(path+"/execution/finish", json=finish).status_code == 409
    old = c.get(path+"/execution/status").json()["execution"]
    assert old["state"] == "stale" and old["receipt"] == receipt
    assert old["review_decision"] is None
    human()
    assert c.get(path).json()["status"] == "in_progress"
    as_hermes(monkeypatch)
    renewed = c.post(path+"/lease/claim", json={}).json()["token"]
    assert renewed != token
    new_execution = enqueue(c, path, renewed, request_spec())
    assert new_execution["state"] == "queued" and new_execution["id"] != job["id"]
    with core.session_factory()() as db:
        historical = db.get(HermesExecution, UUID(job["id"]))
        assert historical.state == "stale" and historical.receipt["candidate_sha"] == CANDIDATE


@pytest.mark.parametrize("drift", ["base", "candidate"])
def test_verified_provider_ref_drift_marks_review_stale_not_transport(client, monkeypatch, drift):
    from projectboard import code_routes
    real_provider_evidence = execution_routes.provider_evidence
    c, ws, tid, path, job, receipt = validated_review_fixture(client, monkeypatch)
    as_hermes(monkeypatch)
    token = c.post(path+"/lease/claim", json={}).json()["token"]
    finish = {"token": token, "outcome": "review", "note": "Check current provider", "job_id": job["id"],
              "candidate_sha": CANDIDATE, "recommendation": "review_ready"}

    def unavailable(*args, **kwargs):
        raise HTTPException(502, "Provider verification unavailable")

    monkeypatch.setattr(execution_routes, "provider_evidence", unavailable)
    assert c.post(path+"/execution/finish", json=finish).status_code == 502
    assert c.get(path+"/execution/status").json()["execution"]["state"] == "validated"

    monkeypatch.setattr(execution_routes, "provider_evidence", real_provider_evidence)
    monkeypatch.setattr(code_routes, "gitea", lambda: SimpleNamespace(base=INSTANCE, token="fixture"))
    monkeypatch.setattr(code_routes, "resolve_review_ref", lambda *args: "f"*40 if drift == "base" else BASE)
    if drift == "candidate":
        class DriftClient:
            def __init__(self, **kwargs):
                pass
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def get(self, url, **kwargs):
                return httpx.Response(200, json={"commit": {"id": "f"*40}}, request=httpx.Request("GET", url))
        monkeypatch.setattr(execution_routes.httpx, "Client", DriftClient)

    assert c.post(path+"/execution/finish", json=finish).status_code == 409
    old = c.get(path+"/execution/status").json()["execution"]
    assert old["state"] == "stale" and old["receipt"] == receipt
    assert old["review_decision"] is None
    human()
    assert c.get(path).json()["status"] == "in_progress"
    as_hermes(monkeypatch)
    renewed = c.post(path+"/lease/claim", json={}).json()["token"]
    assert renewed != token


def test_new_comment_during_typed_analysis_releases_claim(client, monkeypatch):
    c, ws, (pid,), tid, path, _, token = fixture(client, monkeypatch)
    human()
    assert c.put("/api/v1/projects/"+pid+"/execution/types", json={"items": [{"task_id": tid, "mode": "analysis"}]}).status_code == 200
    as_hermes(monkeypatch)
    assert c.post(path+"/lease/heartbeat", json={"token": token}).status_code == 409
    token = c.post(path+"/lease/claim", json={}).json()["token"]
    human()
    assert c.post(path+"/comments", json={"body": "Additional analysis constraint"}).status_code == 201
    as_hermes(monkeypatch)
    finish = {"token": token, "outcome": "analysis", "note": "Old analysis"}
    assert c.post(path+"/execution/finish", json=finish).status_code == 409
    human()
    assert c.get(path).json()["status"] == "in_progress"
    as_hermes(monkeypatch)
    renewed = c.post(path+"/lease/claim", json={}).json()["token"]
    assert renewed != token
    assert c.post(path+"/execution/finish", json={**finish, "token": renewed,
                  "note": "Updated analysis including new constraint"}).status_code == 200


def test_analysis_requires_author_type_and_waits_without_fake_completion(client, monkeypatch):
    c, ws, (pid,), tid, path, _, token = fixture(client, monkeypatch)
    monkeypatch.setenv("HERMES_TYPED_HANDOFF_REQUIRED", "true")
    assert c.post(path+"/lease/handoff", json={"token": token, "note": "False complete"}).status_code == 409
    types_path = "/api/v1/projects/"+pid+"/execution/types"
    assert c.put(types_path, json={"items": [{"task_id": tid, "mode": "analysis"}]}).status_code == 403
    result = c.post(path+"/execution/finish", json={"token": token, "outcome": "analysis", "note": "Finished analysis"})
    assert result.json() == {"released": True, "outcome": "classification_required"}
    assert c.get(ws+"/agent-queue").json()["tasks"] == []
    as_executor(monkeypatch)
    assert c.get(ws+"/execution/summary").json()["counts"]["classification_pending"] == 1
    human()
    assert c.get(path).json()["status"] == "in_progress"
    assert c.get(path+"/verification").json()["classification_pending"] is True
    assert c.put(path, json={"status": "verification"}).status_code == 409
    assert c.put(types_path, json={"items": [{"task_id": tid, "mode": "analysis"}]}).status_code == 200
    as_hermes(monkeypatch)
    renewed = c.post(path+"/lease/claim", json={}).json()["token"]
    assert c.get(path+"/agent-work-pack").json()["work_type"] == "analysis"
    result = c.post(path+"/execution/finish", json={"token": renewed, "outcome": "analysis", "note": "Finished analysis, classified by author"})
    assert result.json() == {"released": True, "outcome": "analysis"}
    human()
    assert c.get(path).json()["status"] == "verification"


def test_declared_build_cannot_be_finished_as_analysis_or_wrong_patch_type(client, monkeypatch):
    c, ws, (pid,), tid, path, _, token = fixture(client, monkeypatch)
    human()
    types_path = "/api/v1/projects/"+pid+"/execution/types"
    assert c.put(types_path, json={"items": [{"task_id": tid, "mode": "implementation"}]}).status_code == 200
    as_hermes(monkeypatch)
    assert c.post(path+"/lease/heartbeat", json={"token": token}).status_code == 409
    renewed = c.post(path+"/lease/claim", json={}).json()["token"]
    assert c.post(path+"/execution/finish", json={"token": renewed, "outcome": "analysis", "note": "Pretend analysis"}).status_code == 409
    wrong = c.post(path+"/execution/request", headers={"X-Task-Lease": renewed}, json=request_spec("existing_patch"))
    assert wrong.status_code == 409
    job = enqueue(c, path, renewed, request_spec())
    assert job["state"] == "queued"
    human()
    assert c.put(types_path, json={"items": [{"task_id": tid, "mode": "analysis"}]}).status_code == 409


def test_scope_and_retry_fences(client, monkeypatch):
    c, ws, (pid, hidden), tid, path, _, token = fixture(client, monkeypatch, ("FLOW", "OTHER"))
    invalid = c.post(path+"/execution/request", headers={"X-Task-Lease": token},
                     json={**request_spec(), "repository": "team/other"})
    assert invalid.status_code == 409
    job = enqueue(c, path, token, request_spec("existing_patch"))
    as_executor(monkeypatch)
    execution = path+"/execution/"+job["id"]
    assert c.post(execution.replace(pid, hidden)+"/claim", json=claim_body()).status_code == 403
    claim = claim_body()
    c.post(execution+"/claim", json=claim).raise_for_status()
    c.post(execution+"/fail", json={"token": claim["token"], "category": "transport", "detail": "Network interrupted"}).raise_for_status()
    assert c.get(ws+"/execution/queue").json()["jobs"] == []  # transient backoff, no model retry
    with core.session_factory()() as db, db.begin():
        db.get(HermesExecution, UUID(job["id"])).retry_after = datetime.now(timezone.utc)-timedelta(seconds=1)
    assert c.get(ws+"/execution/queue").json()["jobs"][0]["attempts"] == 1
    second = claim_body()
    c.post(execution+"/claim", json=second).raise_for_status()
    with core.session_factory()() as db, db.begin():
        db.get(HermesExecution, UUID(job["id"])).lease_expires_at = datetime.now(timezone.utc)-timedelta(seconds=1)
    assert c.post(execution+"/heartbeat", json=second).status_code == 409
    third = claim_body()
    assert c.post(execution+"/claim", json=third).json()["attempts"] == 3
    assert c.post(execution+"/complete", json=make_receipt({**job, "branch": "old"}, second)).status_code == 409
    c.post(execution+"/fail", json={"token": third["token"], "category": "test_timeout", "detail": "Regression exceeded deadline"}).raise_for_status()
    as_hermes(monkeypatch)
    status = c.get(path+"/execution/status").json()["execution"]
    assert status["state"] == "failed" and status["failure_category"] == "test_timeout"
    new = c.post(path+"/lease/claim", json={}).json()["token"]
    assert c.post(path+"/execution/finish", json={"token": new, "outcome": "analysis", "note": "Not really built"}).status_code == 409


def test_grant_revocation_stops_running_execution(client, monkeypatch):
    c, ws, (pid,), tid, path, _, token = fixture(client, monkeypatch)
    job = enqueue(c, path, token, request_spec())
    as_executor(monkeypatch)
    execution = path+"/execution/"+job["id"]
    claim = claim_body()
    c.post(execution+"/claim", json=claim).raise_for_status()
    with core.session_factory()() as db, db.begin():
        worker = db.scalar(select(Agent).where(Agent.subject == "hermes:svc"))
        worker.permission = "disabled"
    assert c.post(execution+"/heartbeat", json=claim).status_code == 409
    human()
    assert c.get(path+"/execution/status").json()["execution"]["state"] == "stale"


def test_execution_migration_postgres_ddl_is_additive_and_reversible(monkeypatch):
    from io import StringIO
    from importlib import import_module
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    mod = import_module("migrations.versions.0037_hermes_execution")
    sql = StringIO()
    ctx = MigrationContext.configure(dialect_name="postgresql", opts={"as_sql": True, "output_buffer": sql})
    monkeypatch.setattr(mod, "op", Operations(ctx))
    mod.upgrade()
    mod.downgrade()
    output = sql.getvalue()
    assert mod.down_revision == "0036"
    assert "CREATE TABLE hermes_execution" in output
    assert "CREATE INDEX ix_hermes_execution_project_state" in output
    assert "DROP TABLE hermes_execution" in output

def test_work_type_migration_postgres_ddl(monkeypatch):
    from io import StringIO
    from importlib import import_module
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    mod = import_module("migrations.versions.0038_task_work_type")
    sql = StringIO()
    ctx = MigrationContext.configure(dialect_name="postgresql", opts={"as_sql": True, "output_buffer": sql})
    monkeypatch.setattr(mod, "op", Operations(ctx))
    mod.upgrade()
    mod.downgrade()
    assert mod.down_revision == "0037"
    assert "CREATE TABLE task_work_type" in sql.getvalue()
    assert "DROP TABLE task_work_type" in sql.getvalue()


@pytest.mark.parametrize("drift", [False, True])
def test_execution_lease_expires_during_provider_call_no_mutation(client, monkeypatch, drift):
    c, ws, (pid,), tid, path, _, token = fixture(client, monkeypatch)
    job = enqueue(c, path, token, request_spec())
    as_executor(monkeypatch)
    execution = path+"/execution/"+job["id"]
    clock = [datetime.now(timezone.utc)]
    monkeypatch.setattr(execution_routes, "now", lambda: clock[0])
    claim = claim_body()
    claimed = c.post(execution+"/claim", json=claim)
    claimed.raise_for_status()
    expiry = datetime.fromisoformat(claimed.json()["lease_expires_at"])
    calls = []

    def provider_after_expiry(*args, **kwargs):
        calls.append(True)
        clock[0] = expiry+timedelta(seconds=1)
        if drift:
            raise execution_routes.ProviderContextChanged(409, "Provider ref changed after lease expiry")
        return {"commit": {"sha": CANDIDATE, "kind": "commit"}, "ci": None}

    monkeypatch.setattr(execution_routes, "provider_evidence", provider_after_expiry)
    response = c.post(execution+"/complete", json=make_receipt(claimed.json(), claim))
    assert calls == [True]
    assert response.status_code == 409 and "lease" in response.json()["detail"].lower()
    with core.session_factory()() as db:
        row = db.get(HermesExecution, UUID(job["id"]))
        assert row.state == "running" and row.receipt is None
        assert row.failure_category is None and str(row.lease_token) == claim["token"]


@pytest.mark.parametrize("drift", [False, True])
def test_review_lease_expires_during_provider_call_receipt_remains_historical(client, monkeypatch, drift):
    from copy import deepcopy
    from projectboard import lease_guard
    from projectboard.agent_models import Lease
    from projectboard.core_models import Task

    c, ws, tid, path, job, receipt = validated_review_fixture(client, monkeypatch)
    as_hermes(monkeypatch)
    token = c.post(path+"/lease/claim", json={}).json()["token"]
    with core.session_factory()() as db:
        expiry = execution_routes.aware(db.get(Lease, UUID(tid)).expires_at)
        prior_receipt = deepcopy(db.get(HermesExecution, UUID(job["id"])).receipt)
    assert {k: v for k, v in prior_receipt.items() if k != "receipt_fingerprint"} == receipt
    assert prior_receipt.get("receipt_fingerprint")
    clock = [datetime.now(timezone.utc)]

    class ReviewClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0].astimezone(tz) if tz else clock[0].replace(tzinfo=None)

    monkeypatch.setattr(lease_guard, "datetime", ReviewClock)
    calls = []

    def provider_after_expiry(*args, **kwargs):
        calls.append(True)
        clock[0] = expiry+timedelta(seconds=1)
        if drift:
            raise execution_routes.ProviderContextChanged(409, "Provider ref changed after lease expiry")
        return {"commit": {"sha": CANDIDATE, "kind": "commit"}, "ci": None}

    monkeypatch.setattr(execution_routes, "provider_evidence", provider_after_expiry)
    finish = {"token": token, "outcome": "review", "note": "Review expired while waiting for provider",
              "job_id": job["id"], "candidate_sha": CANDIDATE, "recommendation": "review_ready"}
    response = c.post(path+"/execution/finish", json=finish)
    assert calls == [True]
    assert response.status_code == 409 and "lease" in response.json()["detail"].lower()
    with core.session_factory()() as db:
        row = db.get(HermesExecution, UUID(job["id"]))
        assert row.state == "validated" and row.receipt == prior_receipt and row.review_decision is None
        assert row.failure_category is None
        assert db.get(Task, UUID(tid)).status == "in_progress"
        assert str(db.get(Lease, UUID(tid)).token) == token
