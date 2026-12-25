"""PB-2102: what keeps the Hermes execution protocol from hanging, looping or claiming too much: no provider call inside
a transaction, a way out for people, limits on waiting and retrying, and lanes the dashboard can stop."""
import time
from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest
from sqlalchemy import event, select, update
from test_core_api import client  # noqa: F401
from test_hermes_execution_api import (CANDIDATE, as_executor, as_hermes, claim_body, enqueue, fixture, make_receipt, request_spec,
                                       validated_review_fixture)
from test_hermes_flow import SUBJECT, expire, human
from projectboard import attestation, auth, core, execution_routes, repository_routes
from projectboard.agent_models import Agent, AgentEvent, Lease
from projectboard.agent_routes import attempts
from projectboard.core_models import Task
from projectboard.execution_contract import MAX_TRANSIENT_ATTEMPTS
from projectboard.execution_models import HermesExecution
from projectboard.main import app
from projectboard.verification_models import Criterion, Evidence


def tick():
    time.sleep(0.02)  # distinct timestamps on coarse clocks


def age(job_id, **values):
    with core.session_factory()() as db, db.begin():
        db.execute(update(HermesExecution).where(HermesExecution.id == UUID(job_id)).values(**values))


def stored(job_id):
    with core.session_factory()() as db:
        return db.get(HermesExecution, UUID(job_id))


@pytest.fixture
def transactions(client):
    """The connections with an open transaction right now."""
    active = set()
    engine = core.session_factory()().get_bind()
    event.listen(engine, "begin", active.add)
    for name in ("commit", "rollback"):
        event.listen(engine, name, active.discard)
    return active


def provider(monkeypatch, transactions, during=lambda: None, ci=True):
    """A provider that insists on being called without a transaction, and lets a test act while it "answers"."""
    calls = []

    def answer(target, sha, branch, *, check_ci=False):
        assert not transactions, "Gitea is asked while a transaction (and the project lock) is held"
        calls.append((target.full_name, sha, branch, check_ci))
        during()
        return {"commit": {"sha": sha, "kind": "commit"}, "ci": {"sha": sha, "kind": "ci"} if check_ci and ci else None}
    monkeypatch.setattr(execution_routes, "provider_evidence", answer)
    return calls


def as_owner(c, method, url, body):
    """A person acts while a worker's request is in flight, then the worker's identity is back."""
    before = dict(app.dependency_overrides)
    human()
    try:
        return c.request(method, url, json=body)
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(before)


def running(client, monkeypatch):
    c, ws, (pid,), tid, path, criterion, token = fixture(client, monkeypatch)
    job = enqueue(c, path, token, request_spec())
    as_executor(monkeypatch)
    claim = claim_body()
    claimed = c.post(f"{path}/execution/{job['id']}/claim", json=claim).json()
    return c, ws, tid, path, criterion, claimed, claim


# ---------------------------------------------------------------- C1: no provider call inside a transaction

def test_receipt_and_review_ask_gitea_without_a_transaction(client, monkeypatch, transactions):
    c, ws, tid, path, criterion, job, claim = running(client, monkeypatch)
    calls = provider(monkeypatch, transactions)
    assert c.post(f"{path}/execution/{job['id']}/complete", json=make_receipt(job, claim)).json()["state"] == "validated"
    as_hermes(monkeypatch)
    token = c.post(path+"/lease/claim", json={}).json()["token"]
    reference = f"execution:{job['id']}@{CANDIDATE}"
    for kind in ("test", "ci"):
        assert c.post(f"{path}/criteria/{criterion}/evidence", headers={"X-Task-Lease": token},
                      json={"kind": kind, "reference": reference}).status_code == 201
    done = c.post(path+"/execution/finish", json={"token": token, "outcome": "review", "note": "Read it", "job_id": job["id"],
                                                  "candidate_sha": CANDIDATE, "recommendation": "merge_recommended"})
    assert done.status_code == 200
    assert calls == [("team/app", CANDIDATE, job["branch"], check_ci) for check_ci in (False, True, True)]


def test_an_answer_that_comes_too_late_changes_nothing(client, monkeypatch, transactions):
    c, ws, tid, path, criterion, job, claim = running(client, monkeypatch)
    url = f"{path}/execution/{job['id']}"
    provider(monkeypatch, transactions, lambda: as_owner(c, "POST", url+"/withdraw", {"reason": "Doing it myself"}).raise_for_status())
    assert c.post(url+"/complete", json=make_receipt(job, claim)).status_code == 409
    row = stored(job["id"])
    assert row.state == "withdrawn" and row.receipt is None


def test_ci_evidence_is_refused_when_the_card_changed_meanwhile(client, monkeypatch, transactions):
    c, ws, tid, path, job, _ = validated_review_fixture(client, monkeypatch)
    human()
    criterion = c.get(path+"/verification").json()["criteria"][0]["id"]
    as_hermes(monkeypatch)
    token = c.post(path+"/lease/claim", json={}).json()["token"]
    provider(monkeypatch, transactions,
             lambda: as_owner(c, "POST", f"{path}/execution/{job['id']}/withdraw", {"reason": "Stop"}).raise_for_status())
    result = c.post(f"{path}/criteria/{criterion}/evidence", headers={"X-Task-Lease": token},
                    json={"kind": "ci", "reference": f"execution:{job['id']}@{CANDIDATE}"})
    assert result.status_code == 409
    with core.session_factory()() as db:
        assert db.scalar(select(Evidence.id)) is None


def test_a_persons_attestation_asks_gitea_without_a_transaction(client, monkeypatch, transactions):
    c, ws, (pid,), tid, path, criterion, token = fixture(client, monkeypatch)
    human()
    assert c.get(path).status_code == 200
    expire(tid)
    from types import SimpleNamespace
    from test_hermes_execution_api import INSTANCE
    monkeypatch.setattr(repository_routes, "provider_access", lambda subject, kind: SimpleNamespace(base=INSTANCE, token="x"))

    def attest(provider, name, sha, kind, required):
        assert not transactions
        return {"sha": sha, "kind": kind}
    monkeypatch.setattr(attestation, "attest", attest)
    with core.session_factory()() as db:
        repository = db.scalar(select(execution_routes.Repository.id))
    result = c.post(f"{path}/criteria/{criterion}/attest", json={"repository_id": str(repository), "sha": CANDIDATE, "kind": "commit"})
    assert result.status_code == 201
    with core.session_factory()() as db:
        row = db.get(Evidence, UUID(result.json()["id"]))
        assert row.reference == f"gitea:team/app@{CANDIDATE}" and row.attestation["repository_id"] == str(repository)


def test_ci_statuses_are_read_from_a_bounded_number_of_pages(monkeypatch):
    import httpx
    from types import SimpleNamespace
    pages = []

    def handle(request):
        if request.url.path.endswith("/statuses"):
            pages.append(int(request.url.params["page"]))
            return httpx.Response(200, json=[{"context": f"other-{pages[-1]}-{n}", "status": "success"} for n in range(50)])
        return httpx.Response(200, json={"state": "success", "sha": CANDIDATE})
    real = httpx.Client
    monkeypatch.setattr(attestation.httpx, "Client", lambda **kwargs: real(transport=httpx.MockTransport(handle)))
    source = SimpleNamespace(base="https://git.example", token="x")
    with pytest.raises(ValueError):
        attestation.attest(source, "team/app", CANDIDATE, "ci", ["backend"])
    assert pages == list(range(1, attestation.MAX_STATUS_PAGES + 1))
    pages.clear()
    assert attestation.attest(source, "team/app", CANDIDATE, "ci", ["other-1-3"])["contexts"]["other-1-3"] == "success"
    assert pages == [1]  # nothing more to find


# ---------------------------------------------------------------- C2: a way out, and an end to waiting

def test_a_person_can_take_the_card_back(client, monkeypatch):
    c, ws, tid, path, criterion, job, claim = running(client, monkeypatch)
    url = f"{path}/execution/{job['id']}"
    body = {"reason": "No executor is running"}
    assert c.post(url+"/withdraw", json=body).status_code == 403  # the executor itself
    as_hermes(monkeypatch)
    assert c.post(url+"/withdraw", json=body).status_code == 403
    human()
    assert c.put(path, json={"status": "verification"}).status_code == 409
    assert c.post(url+"/withdraw", json={"reason": " "}).status_code == 422
    withdrawn = c.post(url+"/withdraw", json=body)
    assert withdrawn.status_code == 200 and withdrawn.json()["state"] == "withdrawn"
    assert c.post(url+"/withdraw", json=body).json() == withdrawn.json()
    assert any(body["reason"] in row["body"] for row in c.get(path+"/comments").json())
    # The normal rules apply again.
    assert "execution" not in c.get(path+"/verification").json()
    assert c.put(path, json={"status": "verification"}).status_code == 200
    as_executor(monkeypatch)
    assert c.post(url+"/heartbeat", json=claim).status_code == 409
    assert c.post(url+"/complete", json=make_receipt(job, claim)).status_code == 409
    assert c.get(ws+"/execution/queue").json()["jobs"] == []
    summary = c.get(ws+"/execution/summary")
    assert summary.status_code == 200 and set(summary.json()["counts"]) == {
        "queued", "running", "validated", "failed", "stale", "classification_pending"}


def test_a_withdrawn_job_does_not_bring_an_older_one_back(client, monkeypatch):
    c, ws, tid, path, criterion, job, claim = running(client, monkeypatch)
    c.post(f"{path}/execution/{job['id']}/fail", json={"token": claim["token"], "category": "test_failed", "detail": "x"}).raise_for_status()
    tick()
    as_hermes(monkeypatch)
    token = c.post(path+"/lease/claim", json={}).json()["token"]
    second = enqueue(c, path, token, {**request_spec(), "patch": "diff --git a/app.py b/app.py\n# other\n"})
    human()
    assert c.post(f"{path}/execution/{job['id']}/withdraw", json={"reason": "Old"}).status_code == 409
    c.post(f"{path}/execution/{second['id']}/withdraw", json={"reason": "Stop"}).raise_for_status()
    assert c.put(path, json={"status": "verification"}).status_code == 200


@pytest.mark.parametrize("state", ["queued", "running"])
def test_a_request_nobody_picks_up_frees_the_card(client, monkeypatch, state):
    c, ws, (pid,), tid, path, criterion, token = fixture(client, monkeypatch)
    body = request_spec()
    job = enqueue(c, path, token, body)
    assert c.post(path+"/lease/claim", json={}).status_code == 409
    long_ago = datetime.now(timezone.utc) - timedelta(hours=25)
    age(job["id"], state=state, updated_at=long_ago, lease_expires_at=long_ago if state == "running" else None)
    assert [task["id"] for task in c.get(ws+"/agent-queue").json()["tasks"]] == [tid]
    as_executor(monkeypatch)
    assert c.get(ws+"/execution/queue").json()["jobs"] == []
    late = c.post(f"{path}/execution/{job['id']}/claim", json=claim_body())
    assert late.status_code == 409 and "in time" in late.json()["detail"]
    as_hermes(monkeypatch)
    claimed = c.post(path+"/lease/claim", json={})
    assert claimed.status_code == 200
    status = c.get(path+"/execution/status").json()["execution"]
    assert (status["state"], status["failure_category"]) == ("failed", "expired")
    # The change itself was never judged, so the same one may be asked again.
    assert c.post(path+"/execution/request", headers={"X-Task-Lease": claimed.json()["token"]},
                  json={**body, "request_id": str(UUID(int=7))}).status_code == 201


def test_infrastructure_trouble_ends(client, monkeypatch):
    c, ws, tid, path, criterion, job, claim = running(client, monkeypatch)
    url = f"{path}/execution/{job['id']}"
    body = {"category": "transport", "detail": "Gitea unreachable"}
    assert c.post(url+"/fail", json={**body, "token": claim["token"]}).json()["state"] == "queued"
    age(job["id"], attempts=MAX_TRANSIENT_ATTEMPTS - 1, retry_after=None)
    claim = claim_body()
    c.post(url+"/claim", json=claim).raise_for_status()
    ended = c.post(url+"/fail", json={**body, "token": claim["token"]}).json()
    assert ended["state"] == "failed" and ended["retry_after"] is None


# ---------------------------------------------------------------- C4: the attempt limit counts executions

def test_failed_executions_count_as_attempts(client, monkeypatch):
    c, ws, (pid,), tid, path, criterion, token = fixture(client, monkeypatch)
    for number in range(3):
        job = enqueue(c, path, token, {**request_spec(), "patch": f"diff --git a/app.py b/app.py\n# {number}\n"})
        tick()
        as_executor(monkeypatch)
        claim = claim_body()
        c.post(f"{path}/execution/{job['id']}/claim", json=claim).raise_for_status()
        c.post(f"{path}/execution/{job['id']}/fail",
               json={"token": claim["token"], "category": "test_failed", "detail": "x"}).raise_for_status()
        tick()
        as_hermes(monkeypatch)
        answer = c.post(path+"/lease/claim", json={})
        if number < 2:
            token = answer.json()["token"]
        tick()
    assert answer.status_code == 409 and "repeated attempts" in answer.json()["detail"]
    with core.session_factory()() as db:
        task = db.get(Task, UUID(tid))
        assert task.status == "ready" and "3 attempts" in task.blocker


def test_a_proposed_task_is_neither_an_attempt_nor_a_result(client, monkeypatch):
    c, ws, (pid,), tid, path, criterion, token = fixture(client, monkeypatch)
    with core.session_factory()() as db, db.begin():
        worker = db.scalar(select(Agent).where(Agent.subject == SUBJECT))
        before = attempts(db, UUID(tid), worker.id)
        db.add(AgentEvent(project_id=UUID(pid), agent_id=worker.id, task_id=UUID(tid), action="propose", note="",
                          created_at=datetime.now(timezone.utc)+timedelta(seconds=1)))
        db.flush()
        assert before == 1 == attempts(db, UUID(tid), worker.id)


def test_a_tested_candidate_is_still_reviewed_after_earlier_failures(client, monkeypatch, transactions):
    c, ws, (pid,), tid, path, criterion, token = fixture(client, monkeypatch)
    provider(monkeypatch, transactions)
    for number in range(3):
        job = enqueue(c, path, token, {**request_spec(), "patch": f"diff --git a/app.py b/app.py\n# {number}\n"})
        tick()
        as_executor(monkeypatch)
        claim = claim_body()
        claimed = c.post(f"{path}/execution/{job['id']}/claim", json=claim).json()
        if number < 2:
            c.post(f"{path}/execution/{job['id']}/fail", json={"token": claim["token"], "category": "test_failed", "detail": "x"}).raise_for_status()
        else:
            c.post(f"{path}/execution/{job['id']}/complete", json=make_receipt(claimed, claim)).raise_for_status()
        tick()
        as_hermes(monkeypatch)
        token = c.post(path+"/lease/claim", json={}).json()["token"]
        tick()
    # That review claim is the one chance; letting it lapse is a fruitless attempt like any other.
    expire(tid)
    assert c.post(path+"/lease/claim", json={}).status_code == 409


# ---------------------------------------------------------------- C5 and C6: strict by default, honest about the review

def test_free_text_results_are_refused_by_default(client, monkeypatch):
    monkeypatch.delenv("HERMES_TYPED_HANDOFF_REQUIRED", raising=False)
    c, ws, (pid,), tid, path, criterion, token = fixture(client, monkeypatch)
    assert c.post(f"{path}/criteria/{criterion}/evidence", headers={"X-Task-Lease": token},
                  json={"kind": "test", "reference": "All tests passed"}).status_code == 409
    assert c.post(path+"/lease/handoff", json={"token": token, "note": "Implemented and tested"}).status_code == 409


def card(tid):
    with core.session_factory()() as db:
        task = db.get(Task, UUID(tid))
        return task.status, task.blocker or ""


def finish_analysis(c, path, token):
    return c.post(path+"/execution/finish", json={"token": token, "outcome": "analysis", "note": "What I found, with sources"})


def set_type(c, monkeypatch, pid, tid, mode):
    human()
    c.put(f"/api/v1/projects/{pid}/execution/types", json={"items": [{"task_id": tid, "mode": mode}]}).raise_for_status()
    as_hermes(monkeypatch)
    tick()


@pytest.mark.parametrize("required", ["true", "false"])
def test_without_an_executor_an_analysis_can_be_finished(client, monkeypatch, required):
    """The first rollout: Hermes works, nobody serves the execution queue."""
    monkeypatch.setenv("HERMES_TYPED_HANDOFF_REQUIRED", required)
    c, ws, (pid,), tid, path, criterion, token = fixture(client, monkeypatch)
    lease = {"X-Task-Lease": token}
    url = path+"/criteria/"+criterion+"/evidence"
    assert c.post(url, headers=lease, json={"kind": "document", "reference": "comment 1"}).status_code == 201
    unproven = c.post(url, headers=lease, json={"kind": "test", "reference": "npm test"})
    assert unproven.status_code == (409 if required == "true" else 201)
    # Without a type from a person the result is kept, and the card waits for that type.
    assert finish_analysis(c, path, token).json()["outcome"] == "classification_required"
    assert c.get(ws+"/agent-queue").json()["tasks"] == [] and card(tid)[0] == "in_progress"
    set_type(c, monkeypatch, pid, tid, "analysis")
    token = c.post(path+"/lease/claim", json={}).json()["token"]
    assert finish_analysis(c, path, token).json() == {"released": True, "outcome": "analysis"}
    assert card(tid)[0] == "verification"


def test_without_an_executor_a_change_ends_with_a_blocked_card(client, monkeypatch):
    c, ws, (pid,), tid, path, criterion, token = fixture(client, monkeypatch)
    long_ago = datetime.now(timezone.utc) - timedelta(hours=25)
    for _ in range(3):
        job = enqueue(c, path, token, request_spec())
        assert c.get(ws+"/agent-queue").json()["tasks"] == []
        age(job["id"], updated_at=long_ago)
        tick()
        answer = c.post(path+"/lease/claim", json={})
        token = answer.json().get("token")
        if token:  # what was requested as a change cannot be handed in as an analysis
            assert finish_analysis(c, path, token).status_code == 409
        tick()
    assert answer.status_code == 409
    status, blocker = card(tid)
    assert status == "ready" and "3 attempts" in blocker


def test_an_old_bridge_cannot_finish_while_the_typed_result_is_required(client, monkeypatch):
    c, ws, (pid,), tid, path, criterion, token = fixture(client, monkeypatch)
    body = {"token": token, "note": "Result in free text"}
    assert c.post(path+"/lease/handoff", json=body).status_code == 409
    monkeypatch.setenv("HERMES_TYPED_HANDOFF_REQUIRED", "false")
    assert c.post(path+"/lease/handoff", json=body).json() == {"released": True}
    assert card(tid)[0] == "verification"


def test_a_workers_review_is_recorded_as_its_own_recommendation(client, monkeypatch, transactions):
    c, ws, tid, path, job, _ = validated_review_fixture(client, monkeypatch)
    provider(monkeypatch, transactions)
    as_hermes(monkeypatch)
    token = c.post(path+"/lease/claim", json={}).json()["token"]
    c.post(path+"/execution/finish", json={"token": token, "outcome": "review", "note": "Looks right", "job_id": job["id"],
                                           "candidate_sha": CANDIDATE, "recommendation": "review_ready"}).raise_for_status()
    human()
    assert c.get(path+"/verification").json()["execution"]["self_review"] is True
    note = c.get(path+"/comments").json()[-1]["body"]
    assert note.startswith("RECOMMENDATION review_ready (self-review") and "not an approval" in note
    assert c.put(path, json={"status": "done"}).status_code == 409  # the criterion still needs a person


# ---------------------------------------------------------------- C7: a pause the server enforces

def lanes(c, ws, body, lane="standard"):
    return as_owner(c, "PUT", f"{ws}/worker-lanes/{lane}", body)


def test_a_paused_lane_stops_claims_requests_and_running_work(client, monkeypatch):
    c, ws, (pid,), tid, path, criterion, token = fixture(client, monkeypatch)
    other = as_owner(c, "POST", f"/api/v1/projects/{pid}/tasks", {"title": "Urgent", "status": "ready", "priority": "high"}).json()["id"]
    assert lanes(c, ws, {"paused": True, "reason": "Budget reached", "revision": 5}).status_code == 200
    asked = c.post(path+"/execution/request", headers={"X-Task-Lease": token}, json=request_spec())
    assert asked.status_code == 409 and "Budget reached" in asked.json()["detail"]
    beat = c.post(path+"/lease/heartbeat", json={"token": token})
    assert beat.status_code == 409 and "paused" in beat.json()["detail"]
    with core.session_factory()() as db:
        assert db.get(Lease, UUID(tid)) is None and db.get(Task, UUID(tid)).status == "in_progress"
    assert c.post(path+"/lease/claim", json={}).status_code == 409
    queue = c.get(ws+"/agent-queue").json()
    assert [task["id"] for task in queue["tasks"]] == [other] and queue["paused_lanes"] == ["standard"]
    assert queue["counts"]["standard"] == 1  # still waiting, so the dashboard sees it
    assert [task["id"] for task in c.get(f"/api/v1/projects/{pid}/agent-ready-tasks").json()["tasks"]] == [other]
    assert c.post(f"/api/v1/projects/{pid}/tasks/{other}/lease/claim", json={}).status_code == 200  # the other lane runs

    assert lanes(c, ws, {"paused": False, "revision": 6}).status_code == 200
    token = c.post(path+"/lease/claim", json={}).json()["token"]
    with core.session_factory()() as db:
        agent = db.scalar(select(Agent.id).where(Agent.subject == SUBJECT))
        from projectboard.agent_routes import attempts
        assert attempts(db, UUID(tid), agent) == 1  # being stopped is not a failed attempt
    job = enqueue(c, path, token, request_spec())
    as_executor(monkeypatch)
    url, claim = f"{path}/execution/{job['id']}", claim_body()
    lanes(c, ws, {"paused": True, "revision": 7})
    assert c.get(ws+"/execution/queue").json()["jobs"] == []
    assert c.post(url+"/claim", json=claim).status_code == 409 and stored(job["id"]).state == "queued"
    lanes(c, ws, {"paused": False, "revision": 8})
    c.post(url+"/claim", json=claim).raise_for_status()
    lanes(c, ws, {"paused": True, "revision": 9})
    assert c.post(url+"/heartbeat", json=claim).status_code == 409
    row = stored(job["id"])
    assert row.state == "queued" and row.lease_token is None
    lanes(c, ws, {"paused": False, "revision": 10})
    assert c.post(url+"/claim", json=claim_body()).status_code == 200


@pytest.mark.parametrize("state", ("queued", "running"))
def test_a_long_pause_does_not_expire_the_work_that_waits(client, monkeypatch, state):
    c, ws, tid, path, criterion, job, claim = running(client, monkeypatch)
    url = f"{path}/execution/{job['id']}"
    lanes(c, ws, {"paused": True, "revision": 1})
    if state == "queued":
        assert c.post(url+"/heartbeat", json=claim).status_code == 409
    long_ago = datetime.now(timezone.utc) - timedelta(hours=60)
    age(job["id"], updated_at=long_ago, **({"lease_expires_at": long_ago} if state == "running" else {}))
    assert stored(job["id"]).state == state
    as_hermes(monkeypatch)
    assert c.post(path+"/lease/claim", json={}).status_code == 409  # a worker that tries during the pause changes nothing
    assert stored(job["id"]).state == state
    lanes(c, ws, {"paused": False, "revision": 2})
    as_executor(monkeypatch)
    assert c.post(url+"/claim", json=claim_body()).status_code == 200


def test_who_decides_about_a_lane(client, monkeypatch):
    c, ws, (pid,), tid, path, criterion, token = fixture(client, monkeypatch)
    url = ws+"/worker-lanes/standard"
    assert c.put(url, json={"paused": False}).status_code == 403  # Hermes
    as_executor(monkeypatch)
    assert c.put(url, json={"paused": False}).status_code == 403
    assert lanes(c, ws, {"paused": True}, "everything").status_code == 422
    # The dashboard's own delegated client, with a grant; another agent with the same grant may not.
    monkeypatch.setenv("OIDC_DELEGATED_CLIENTS", '{"client":"hermes","dash":"dashboard","chat":"chatgpt"}')
    for audience, label, expected in (("dash", "dashboard", 200), ("chat", "chatgpt", 403)):
        monkeypatch.setattr(auth, "verify", lambda *args, audience=audience: {"sub": "svc", "aud": audience})
        assert c.put(url, json={"paused": True, "revision": 3}).status_code == 403  # no grant yet
        assert as_owner(c, "PUT", ws+"/agents", {"subject": label+":svc", "permission": "claim", "project_ids": [pid]}).status_code == 200
        assert c.put(url, json={"paused": True, "revision": 3}).status_code == expected
    assert lanes(c, ws, {"paused": False, "revision": 2}).status_code == 409  # an older decision
    human()
    state = {row["lane"]: row for row in c.get(ws+"/worker-lanes").json()["lanes"]}
    assert state["standard"]["paused"] and state["standard"]["updated_by"] == "dashboard:svc" and state["standard"]["revision"] == 3
    assert not state["complex"]["paused"]


# ---------------------------------------------------------------- P2, P3 and M3

def test_working_on_a_card_keeps_its_lease(client, monkeypatch):
    c, ws, (pid,), tid, path, criterion, token = fixture(client, monkeypatch)

    def left(seconds=None):
        with core.session_factory()() as db, db.begin():
            lease = db.get(Lease, UUID(tid))
            if seconds is not None:
                lease.expires_at = datetime.now(timezone.utc) + timedelta(seconds=seconds)
            expiry = lease.expires_at
        return (expiry.replace(tzinfo=timezone.utc) - datetime.now(timezone.utc)).total_seconds()

    comment = lambda body: c.post(path+"/comments", headers={"X-Task-Lease": token}, json={"body": body})  # noqa: E731
    left(60)
    assert comment("Halfway").status_code == 201
    assert 280 < left() <= 300
    left(1500)
    assert comment("Further").status_code == 201
    assert left() > 1400  # never shortened
    left(60)
    lanes(c, ws, {"paused": True})
    assert comment("Still here").status_code == 201
    assert left() <= 60  # a paused lane runs out


def test_queue_tells_what_a_monitor_needs_to_hold_back(client, monkeypatch):
    c, ws, (pid,), tid, path, criterion, token = fixture(client, monkeypatch)
    base = f"/api/v1/projects/{pid}/tasks"
    ids = [as_owner(c, "POST", base, {"title": title, "status": "ready"}).json()["id"] for title in ("Plain", "Described", "Delivered")]
    as_owner(c, "POST", f"{base}/{ids[1]}/criteria", {"description": "Page loads"}).raise_for_status()
    as_owner(c, "PUT", f"{base}/{ids[2]}/plan", {"assignee": SUBJECT}).raise_for_status()
    as_owner(c, "PUT", f"{base}/{ids[2]}", {"status": "verification"}).raise_for_status()
    queue = c.get(ws+"/agent-queue").json()
    assert queue["open_reviews"] == 1
    assert {task["id"]: task["has_criteria"] for task in queue["tasks"]} == {ids[0]: False, ids[1]: True}
    assert [task["id"] for task in c.get(ws+"/agent-queue?require_criteria=true").json()["tasks"]] == [ids[1]]


def test_lists_keep_the_order_in_which_they_were_written(client, monkeypatch):
    c, ws, (pid,), tid, path, criterion, token = fixture(client, monkeypatch)
    names = [f"Step {number}" for number in range(12)]
    human()
    expire(tid)
    for name in names:
        assert c.post(path+"/checklist", json={"title": name}).status_code == 201
        assert c.post(path+"/criteria", json={"description": name}).status_code == 201
    first = c.get(path+"/verification").json()["criteria"][0]
    assert c.post(f"{path}/criteria/{first['id']}/revision", json={"description": "Regression passed twice"}).status_code == 201
    expected = ["Regression passed twice", *names]
    assert [item["description"] for item in c.get(path+"/verification").json()["criteria"]] == expected
    assert [item["title"] for item in c.get(path+"/details").json()["checklist"]] == names
    with core.session_factory()() as db, db.begin():
        from projectboard.verification_engine import restart_verification
        middle = db.scalar(select(Criterion).where(Criterion.description == "Step 5"))
        db.add(Evidence(criterion_id=middle.id, kind="manual", reference="x", submitted_by="alice", created_at=datetime.now(timezone.utc)))
        db.flush()
        restart_verification(db, UUID(tid))
    assert [item["description"] for item in c.get(path+"/verification").json()["criteria"]] == expected
    as_hermes(monkeypatch)
    c.post(path+"/lease/claim", json={}).raise_for_status()
    pack = c.get(path+"/agent-work-pack").json()
    assert [item["title"] for item in pack["checklist"]] == names
    assert [item["description"] for item in pack["criteria"]] == expected
