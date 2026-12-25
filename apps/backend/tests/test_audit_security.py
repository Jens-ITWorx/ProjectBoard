"""PB-2101: the access rules from the audit of 24 December 2026, each with what is refused and what still works."""
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import httpx
import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.testclient import TestClient
from sqlalchemy import select

from projectboard import (agent_routes, auth, clock, code_routes, core, member_routes, operations, planning_routes,
                          recurrence, recurring_worker, repository_routes, task_table, ux_routes, verification_routes,
                          workspaces)
from projectboard.agent_models import Agent, AgentEvent, Lease
from projectboard.auth import identity
from projectboard.main import app
from projectboard.models import Membership
from test_code_read import FILES, Response, fake_gitea, link
from test_core_api import client  # noqa: F401  (fixture)
from test_hermes_flow import grant, hermes, setup

ALL = (agent_routes, member_routes, verification_routes, repository_routes, planning_routes, task_table, ux_routes, recurrence)


def as_(subject):
    app.dependency_overrides[identity] = lambda: subject


@pytest.fixture
def board(client, monkeypatch):  # noqa: F811
    c, wid = client
    for module in ALL:
        monkeypatch.setattr(module, "session_factory", core.session_factory)
    ws = f"/api/v1/workspaces/{wid}"
    pid = c.post(ws + "/projects", json={"name": "P", "key": "PP"}).json()["id"]
    return SimpleNamespace(c=c, ws=ws, wid=UUID(wid), pid=pid, base=f"/api/v1/projects/{pid}")


def new_task(b, title="T", **values):
    return b.c.post(b.base + "/tasks", json={"title": title, **values}).json()["id"]


def agent(b, subject="worker", permission="claim"):
    r = b.c.put(b.ws + "/agents", json={"subject": subject, "permission": permission, "project_ids": [b.pid]})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def claim(b, task, subject="worker"):
    as_(subject)
    r = b.c.post(f"{b.base}/tasks/{task}/lease/claim", json={})
    assert r.status_code == 200, r.text
    return {"X-Task-Lease": r.json()["token"]}


# --- S1: an agent with a lease does the work, a person decides about it


def test_agent_with_lease_cannot_finish_or_clear_the_gates(board):
    b = board
    task, other = new_task(b), new_task(b, "Other")
    path = f"{b.base}/tasks/{task}"
    item = b.c.post(path + "/checklist", json={"title": "Security review"}).json()["id"]
    agent(b)
    lease = claim(b, task)
    for status in ("done", "cancelled", "ready", "inbox"):
        assert b.c.put(path, json={"status": status}, headers=lease).status_code == 403, status
    assert b.c.put(path + "/relations", json={"prerequisites": [other], "blocker": None}, headers=lease).status_code == 403
    assert b.c.delete(f"{path}/checklist/{item}", headers=lease).status_code == 403
    assert b.c.put(f"{path}/checklist/{item}", json={"title": "Nothing", "done": True}, headers=lease).status_code == 403
    # The work itself stays possible.
    assert b.c.put(path, json={"title": "Better title", "status": "in_progress"}, headers=lease).status_code == 200
    assert b.c.put(f"{path}/checklist/{item}", json={"title": "Security review", "done": True}, headers=lease).status_code == 200
    assert b.c.post(path + "/checklist", json={"title": "Extra"}, headers=lease).status_code == 201
    assert b.c.put(path, json={"status": "verification"}, headers=lease).json()["status"] == "verification"


def test_person_still_changes_relations_and_checklist(board):
    b = board
    task, other = new_task(b), new_task(b, "Other")
    path = f"{b.base}/tasks/{task}"
    item = b.c.post(path + "/checklist", json={"title": "Old"}).json()["id"]
    assert b.c.put(f"{path}/checklist/{item}", json={"title": "New", "done": False}).status_code == 200
    assert b.c.put(path + "/relations", json={"prerequisites": [other]}).status_code == 200
    assert b.c.delete(f"{path}/checklist/{item}").status_code == 204


def test_agent_proposals_are_limited_per_day(board, monkeypatch):
    b = board
    agent(b)
    monkeypatch.setenv("PROJECTBOARD_AGENT_DAILY_TASKS", "2")
    as_("worker")
    codes = [b.c.post(b.base + "/tasks/inbox", json={"title": f"Idea {n}"}).status_code for n in range(3)]
    assert codes == [201, 201, 429]
    as_("alice")
    assert b.c.post(b.base + "/tasks/inbox", json={"title": "Mine"}).status_code == 201
    with core.session_factory()() as db, db.begin():
        for event in db.scalars(select(AgentEvent).where(AgentEvent.action == "propose")):
            event.created_at = datetime.now(timezone.utc) - timedelta(days=2)
    as_("worker")
    assert b.c.post(b.base + "/tasks/inbox", json={"title": "Tomorrow"}).status_code == 201


# --- S2: one caller cannot use up somebody else's budget


@pytest.fixture
def limited(monkeypatch):
    monkeypatch.setattr(operations, "time", SimpleNamespace(monotonic=lambda: 30.0))
    monkeypatch.setattr(operations, "limit", 3)
    operations.buckets.clear()
    yield
    operations.buckets.clear()


def visitor(address):
    return TestClient(app, raise_server_exceptions=False, client=(address, 4000))


def test_anonymous_traffic_leaves_webhooks_and_other_addresses_alone(limited, monkeypatch):
    monkeypatch.setenv("GITEA_WEBHOOK_SECRET", "s" * 32)
    noisy, other = visitor("203.0.113.7"), visitor("203.0.113.8")
    assert [noisy.get("/api/v1/me").status_code for _ in range(4)] == [401, 401, 401, 429]
    assert other.get("/api/v1/me").status_code == 401
    # Signed deliveries have their own budget, also when they come from the noisy address.
    assert noisy.post("/api/v1/webhooks/gitea", content=b"{}").status_code == 401
    # Random credentials all count against their sender and nobody else.
    codes = [noisy.get("/api/v1/me", headers={"Authorization": f"Bearer x{n}"}).status_code for n in range(16)]
    assert codes[-1] == 429 and 429 not in codes[:10]
    assert other.get("/api/v1/me", headers={"Authorization": "Bearer y"}).status_code != 429


def test_signed_budget_is_bounded_and_only_for_the_signed_routes(limited, monkeypatch):
    monkeypatch.setenv("GITEA_WEBHOOK_SECRET", "s" * 32)
    sender = visitor("203.0.113.9")
    codes = [sender.post("/api/v1/webhooks/gitea", content=b"{}").status_code for _ in range(16)]
    assert codes[:15] == [401] * 15 and codes[15] == 429

    def request(method, path):
        return SimpleNamespace(method=method, url=SimpleNamespace(path=path), headers={}, client=None)

    signed = operations.budgets(request("POST", "/api/v1/integrations/8f14e45f-ceea-467f-a0e6-1b1e2a3c4d5e/events"))
    assert signed[0][0][0] == "signed"
    for method, path in (("GET", "/api/v1/webhooks/gitea"), ("POST", "/api/v1/projects/x/tasks"), ("POST", "/api/v1/webhooks/gitea/more")):
        assert operations.budgets(request(method, path))[0][0][0] == "anonymous", path


# --- S3: an agent registration is not a way to lock people out


def test_owner_and_admin_cannot_be_registered_as_agent(board):
    b = board
    assert b.c.post(b.ws + "/members", json={"subject": "bob", "role": "admin"}).status_code == 201
    assert b.c.post(b.ws + "/members", json={"subject": "svc", "role": "member"}).status_code == 201
    as_("bob")
    for subject in ("alice", "bob"):
        for permission in ("read", "claim", "disabled"):
            assert b.c.put(b.ws + "/agents", json={"subject": subject, "permission": permission}).status_code == 409
    # A service account that was added as a member first can still become an agent.
    assert b.c.put(b.ws + "/agents", json={"subject": "svc", "permission": "read"}).status_code == 200
    as_("alice")
    assert b.c.get(b.ws + "/projects").status_code == 200


def test_registration_can_be_undone_until_the_agent_has_worked(board):
    b = board
    b.c.post(b.ws + "/members", json={"subject": "carol", "role": "member"})
    carol = b.c.put(b.ws + "/agents", json={"subject": "carol", "permission": "read"}).json()["id"]
    as_("carol")
    assert b.c.post(b.base + "/tasks", json={"title": "x"}).status_code == 403
    assert b.c.delete(f"{b.ws}/agents/{carol}").status_code == 403
    as_("alice")
    assert b.c.delete(f"{b.ws}/agents/{carol}").status_code == 204
    assert b.c.delete(f"{b.ws}/agents/{carol}").status_code == 404
    as_("carol")
    assert b.c.post(b.base + "/tasks", json={"title": "x"}).status_code == 201
    # The membership that came with a registration goes with it; an agent with a history stays.
    as_("alice")
    unused = agent(b, "unused")
    assert b.c.delete(f"{b.ws}/agents/{unused}").status_code == 204
    as_("unused")
    assert b.c.get(b.ws + "/projects").status_code == 403
    as_("alice")
    worker, task = agent(b), new_task(b)
    claim(b, task)
    as_("alice")
    assert b.c.delete(f"{b.ws}/agents/{worker}").status_code == 409


def test_last_human_owner_cannot_leave_an_agent_in_charge(board):
    b = board
    b.c.post(b.ws + "/members", json={"subject": "svc", "role": "owner"})
    with core.session_factory()() as db, db.begin():
        db.add(Agent(workspace_id=b.wid, subject="svc", permission="read"))
    assert b.c.delete(b.ws + "/members/alice").status_code == 409
    assert b.c.put(b.ws + "/members/alice", json={"role": "viewer"}).status_code == 409


def test_delegated_client_with_an_owner_role_is_not_a_person(board, monkeypatch):
    b = board
    monkeypatch.setenv("OIDC_DELEGATED_CLIENTS", '{"cid":"chatgpt"}')
    with core.session_factory()() as db, db.begin():
        db.add(Membership(workspace_id=b.wid, subject="chatgpt:alice", role="owner"))
    # It has no rights to lose, so registering it is fine, but it cannot be the owner who stays behind either.
    assert b.c.delete(b.ws + "/members/alice").status_code == 409
    assert b.c.put(b.ws + "/agents", json={"subject": "chatgpt:alice", "permission": "read"}).status_code == 200
    assert b.c.delete(b.ws + "/members/alice").status_code == 409


def test_an_agent_or_client_loses_the_owner_role_while_one_person_owns(board, monkeypatch):
    b = board
    monkeypatch.setenv("OIDC_DELEGATED_CLIENTS", '{"cid":"chatgpt"}')
    with core.session_factory()() as db, db.begin():
        db.add(Agent(workspace_id=b.wid, subject="svc", permission="claim"))
        for subject in ("svc", "chatgpt:bob"):
            db.add(Membership(workspace_id=b.wid, subject=subject, role="owner"))
    for subject in ("svc", "chatgpt:bob"):
        assert b.c.put(f"{b.ws}/members/{subject}", json={"role": "member"}).status_code == 200
        assert b.c.delete(f"{b.ws}/members/{subject}").status_code == 204
    assert b.c.delete(b.ws + "/members/alice").status_code == 409


# --- M8: people get their task back


def test_manager_releases_a_lease(board):
    b = board
    task = new_task(b)
    path = f"{b.base}/tasks/{task}"
    agent(b)
    b.c.post(b.ws + "/members", json={"subject": "mallory", "role": "member"})
    lease = claim(b, task)
    assert b.c.delete(path + "/lease").status_code == 403
    as_("mallory")
    assert b.c.delete(path + "/lease").status_code == 403
    as_("alice")
    assert b.c.put(path, json={"title": "Mine"}).status_code == 409
    assert b.c.delete(path + "/lease").status_code == 204
    assert b.c.delete(path + "/lease").status_code == 204  # nothing left to release
    assert b.c.put(path, json={"title": "Mine"}).status_code == 200
    as_("worker")
    assert b.c.post(path + "/lease/heartbeat", json={"token": lease["X-Task-Lease"]}).status_code == 409


def test_withdrawing_access_ends_the_leases(board):
    b = board
    second = b.c.post(b.ws + "/projects", json={"name": "Q", "key": "QQ"}).json()["id"]
    here, there = new_task(b), b.c.post(f"/api/v1/projects/{second}/tasks", json={"title": "T"}).json()["id"]
    both = {"subject": "worker", "permission": "claim", "project_ids": [b.pid, second]}
    assert b.c.put(b.ws + "/agents", json=both).status_code == 200
    claim(b, here)
    assert b.c.post(f"/api/v1/projects/{second}/tasks/{there}/lease/claim", json={}).status_code == 200
    as_("alice")

    def leased():
        with core.session_factory()() as db:
            return {str(value) for value in db.scalars(select(Lease.task_id))}

    assert b.c.put(b.ws + "/agents", json=both).status_code == 200
    assert leased() == {here, there}
    assert b.c.put(b.ws + "/agents", json={**both, "project_ids": [second]}).status_code == 200
    assert leased() == {there}
    assert b.c.put(b.ws + "/agents", json={**both, "permission": "disabled"}).status_code == 200
    assert leased() == set()
    assert b.c.put(f"{b.base}/tasks/{here}", json={"title": "Free again"}).status_code == 200


# --- S4: linking a repository opens it to agents


def test_only_managers_link_repositories(board):
    from projectboard.repository_models import Repository
    b = board
    with core.session_factory()() as db, db.begin():
        repo = Repository(workspace_id=b.wid, provider="gitea", instance="https://git.test", external_id="9",
                          full_name="team/private", default_branch="main", private=True)
        db.add(repo)
        db.flush()
        path = f"{b.base}/repositories/{repo.id}"
    b.c.post(b.ws + "/members", json={"subject": "mallory", "role": "member"})
    b.c.post(b.ws + "/members", json={"subject": "bob", "role": "admin"})
    as_("mallory")
    assert b.c.put(path).status_code == 403
    as_("bob")
    assert b.c.put(path).status_code == 200
    as_("mallory")
    assert b.c.get(b.base + "/repositories").json()[0]["full_name"] == "team/private"
    assert b.c.delete(path).status_code == 403
    as_("bob")
    assert b.c.delete(path).status_code == 204


# --- S5: secrets are recognised anywhere in the path


@pytest.mark.parametrize("path", [
    "secrets/prod.yaml", "deploy/Secrets/readme.md", "credentials/db.yaml", ".npmrc", "web/.npmrc", ".pypirc", ".netrc",
    "deploy/.htpasswd", "config/prod.env", ".env", "a/.env.production", "terraform.tfstate", "infra/terraform.tfstate.backup",
    "prod.tfvars", ".docker/config.json", "kubeconfig", ".ssh/authorized_keys", ".aws/config", "id_ed25519", "certs/server.key",
    "config/db_password.txt", "api-token", "secrets.py", "client_secret.json", ".git-credentials", ".pgpass"])
def test_secret_files_are_refused(path):
    with pytest.raises(HTTPException) as refused:
        code_routes.clean_path(path)
    assert refused.value.status_code == 403


@pytest.mark.parametrize("path", [
    "", "src/token_utils.py", "src/password_reset.tsx", "web/tokens.css", "docs/secret-rotation.md", "app/environment.py",
    "docker/config.json", "src/env.ts", "tokenizer/vocab.txt", "keys/readme.md", "src/keyboard.ts", ".gitea/workflows/ci.yml"])
def test_ordinary_code_is_served(path):
    assert code_routes.clean_path(path) == path


# --- S6: a person's assistant is not an independent second pair of eyes


def test_evidence_from_own_assistant_is_own_evidence(board, monkeypatch):
    b = board
    monkeypatch.setenv("OIDC_DELEGATED_CLIENTS", '{"cid":"chatgpt","hid":"hermes"}')
    assert b.c.post(b.ws + "/members", json={"subject": "carol", "role": "owner"}).status_code == 201
    task = new_task(b)
    path = f"{b.base}/tasks/{task}"
    criterion = b.c.post(path + "/criteria", json={"description": "c"}).json()["id"]
    agent(b, "chatgpt:alice")
    lease = claim(b, task, "chatgpt:alice")
    evidence = b.c.post(f"{path}/criteria/{criterion}/evidence", json={"kind": "manual", "reference": "done"}, headers=lease).json()["id"]
    b.c.post(path + "/lease/handoff", json={"token": lease["X-Task-Lease"], "note": "x"})
    as_("alice")
    assert b.c.post(f"{path}/evidence/{evidence}/reviews", json={"decision": "approved", "note": "ok"}).status_code == 403
    as_("carol")
    assert b.c.post(f"{path}/evidence/{evidence}/reviews", json={"decision": "approved"}).status_code == 201


def test_a_delegated_admin_is_no_reviewer_to_wait_for(board, monkeypatch):
    b = board
    monkeypatch.setenv("OIDC_DELEGATED_CLIENTS", '{"cid":"chatgpt"}')
    assert b.c.post(b.ws + "/members", json={"subject": "chatgpt:alice", "role": "admin"}).status_code == 201
    path = f"{b.base}/tasks/{new_task(b)}"
    criterion = b.c.post(path + "/criteria", json={"description": "c"}).json()["id"]
    evidence = b.c.post(f"{path}/criteria/{criterion}/evidence", json={"kind": "manual", "reference": "done"}).json()["id"]
    assert b.c.get(path + "/verification").json()["viewer"]["solo"] is True
    review = f"{path}/evidence/{evidence}/reviews"
    as_("chatgpt:alice")
    assert b.c.post(review, json={"decision": "approved", "note": "ok"}).status_code == 403
    as_("alice")
    assert b.c.post(review, json={"decision": "approved", "note": "Checked by hand"}).status_code == 201


def test_person_behind_a_subject(monkeypatch):
    monkeypatch.setenv("OIDC_DELEGATED_CLIENTS", '{"cid":"chatgpt","hid":"hermes","eid":"executor"}')
    assert auth.person("chatgpt:alice") == auth.person("alice") == "alice"
    assert auth.person("hermes:svc") == "hermes:svc" and auth.person("executor:one") == "executor:one"
    assert auth.person("unknown:alice") == "unknown:alice"


# --- S8 and token checks


def test_signature_outside_ascii_is_refused(monkeypatch):
    monkeypatch.setenv("GITEA_WEBHOOK_SECRET", "s" * 32)
    raw = TestClient(app, raise_server_exceptions=False)
    r = raw.post("/api/v1/webhooks/gitea", content=b"{}", headers={"X-Gitea-Signature": "\xe9".encode("latin-1")})
    assert r.status_code == 401


def who(monkeypatch, claims, **env):
    for name in ("ISSUER", "JWKS_URL", "AUDIENCE"):
        monkeypatch.setenv("OIDC_" + name, "app")
    monkeypatch.setenv("OIDC_DELEGATED_CLIENTS", '{"chatgpt-client":"chatgpt"}')
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(auth.jwt, "decode", lambda *a, **k: {})
    monkeypatch.setattr(auth, "verify", lambda *a: claims)
    return auth.identity(SimpleNamespace(scope={}), HTTPAuthorizationCredentials(scheme="Bearer", credentials="x"))


def test_token_that_names_a_delegated_client_never_acts_as_the_person(monkeypatch):
    assert who(monkeypatch, {"sub": "alice", "aud": "app"}) == "alice"
    assert who(monkeypatch, {"sub": "alice", "aud": ["chatgpt-client", "app"]}) == "chatgpt:alice"
    assert who(monkeypatch, {"sub": "alice", "aud": "app", "azp": "chatgpt-client"}) == "chatgpt:alice"


def test_authorized_parties_are_optional(monkeypatch):
    assert who(monkeypatch, {"sub": "alice", "aud": "app", "azp": "other"}) == "alice"
    allowed = {"OIDC_AUTHORIZED_PARTIES": "web, app"}
    assert who(monkeypatch, {"sub": "alice", "aud": "app", "azp": "web"}, **allowed) == "alice"
    for claims in ({"sub": "alice", "aud": "app", "azp": "other"}, {"sub": "alice", "aud": "app"}):
        with pytest.raises(HTTPException) as refused:
            who(monkeypatch, claims, **allowed)
        assert refused.value.status_code == 401


def test_other_token_types_and_clock_differences(monkeypatch):
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(auth, "jwks_client", lambda url: SimpleNamespace(get_signing_key_from_jwt=lambda raw: SimpleNamespace(key=key.public_key())))
    now = int(datetime.now(timezone.utc).timestamp())

    def token(typ=None, header=None, exp=300):
        body = {"iss": "i", "aud": "app", "sub": "alice", "exp": now + exp, "iat": now, **({"typ": typ} if typ else {})}
        return jwt.encode(body, key, algorithm="RS256", headers=header)

    for raw in (token(), token(typ="Bearer"), token(header={"typ": "at+jwt"}), token(exp=-10)):
        assert auth.verify(raw, "i", "https://jwks", ["app"])["sub"] == "alice"
    for raw in (token(typ="ID"), token(typ="Refresh"), token(header={"typ": "logout+jwt"}), token(exp=-120)):
        with pytest.raises(jwt.PyJWTError):
            auth.verify(raw, "i", "https://jwks", ["app"])


# --- reading code


@pytest.fixture
def reader(client, monkeypatch):  # noqa: F811
    c, ws, (pid,) = setup(client, monkeypatch)
    calls = []
    fake_gitea(monkeypatch, calls)
    monkeypatch.setattr(code_routes, "texts", code_routes.TextCache())
    grant(c, ws, [pid])
    base = "/api/v1/projects/" + pid
    tid = c.post(base + "/tasks", json={"title": "Build", "status": "ready"}).json()["id"]
    r = SimpleNamespace(c=c, tid=UUID(tid), calls=calls, url=f"{base}/tasks/{tid}/code", lease={})

    def start(*repositories):
        """Link first and claim after: linking is part of the task's context and would end an earlier claim."""
        for name in repositories:
            link(ws, pid, name)
        hermes()
        r.lease["X-Task-Lease"] = c.post(f"{base}/tasks/{tid}/lease/claim", json={"seconds": 60}).json()["token"]
        return r

    r.start = start
    return r


def test_missing_path_lists_the_nearest_folder(reader, monkeypatch):
    r = reader.start("team/app")
    monkeypatch.setitem(FILES, "src", [{"name": "main.py", "path": "src/main.py", "type": "file", "size": 1},
                                       {"name": "models", "path": "src/models", "type": "dir", "size": 0}])
    answer = r.c.get(r.url, headers=r.lease, params={"path": "src/model/user.py"})
    assert answer.status_code == 404
    assert answer.json()["detail"] == "Path not found at this ref. src contains: models/, main.py"
    root = r.c.get(r.url, headers=r.lease, params={"path": "readme"}).json()["detail"]
    assert root.startswith("Path not found at this ref. The repository root contains: README.md")


def test_slow_and_unreachable_gitea(reader, monkeypatch):
    r = reader.start("team/app")

    def failing(error):
        class Client:
            def __init__(self, **kwargs): pass
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def get(self, url, **kwargs): raise error
        monkeypatch.setattr(code_routes.httpx, "Client", Client)
        return r.c.get(r.url, headers=r.lease).status_code

    assert failing(httpx.ReadTimeout("slow")) == 504
    assert failing(httpx.ConnectError("down")) == 502


def test_working_repository_is_preferred_over_its_public_copy(reader):
    r = reader.start("team/app", "team/app-Public")
    assert r.c.get(r.url, headers=r.lease).json()["repository"] == "team/app"
    assert r.c.get(r.url, headers=r.lease, params={"repository": "team/app-Public"}).json()["repository"] == "team/app-Public"


@pytest.mark.parametrize("names", [("team/app", "team/other"), ("team/a-Public", "team/b-Public"), ("team/a", "team/b", "team/a-Public")])
def test_ambiguous_repositories_must_be_named(names):
    with pytest.raises(HTTPException) as refused:
        code_routes.choose([SimpleNamespace(full_name=name) for name in names])
    assert refused.value.status_code == 422 and names[0] in refused.value.detail


def test_reading_extends_only_a_valid_lease_of_the_reader(reader):
    r = reader.start("team/app")

    def expiry():
        with core.session_factory()() as db:
            value = db.get(Lease, r.tid).expires_at
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)

    before = expiry()
    assert before - datetime.now(timezone.utc) < timedelta(minutes=2)
    assert r.c.get(r.url, headers=r.lease).status_code == 200
    extended = expiry()
    assert timedelta(minutes=9) < extended - datetime.now(timezone.utc) <= timedelta(minutes=10)
    # A longer lease is left as it is, and a lapsed one stays lapsed.
    for moment, status in ((timedelta(minutes=25), 200), (timedelta(minutes=-1), 409)):
        with core.session_factory()() as db, db.begin():
            db.get(Lease, r.tid).expires_at = datetime.now(timezone.utc) + moment
        fixed = expiry()
        assert r.c.get(r.url, headers=r.lease).status_code == status
        assert expiry() == fixed


def test_next_chunk_does_not_download_the_file_again(reader, monkeypatch):
    r = reader.start("team/app")
    first = r.c.get(r.url, headers=r.lease, params={"path": "big.txt"}).json()
    rest = r.c.get(r.url, headers=r.lease, params={"path": "big.txt", "offset": first["next_offset"]}).json()
    assert len(first["content"]) + len(rest["content"]) == 50_000 and rest["next_offset"] is None
    assert len(r.calls) == 1
    # A symbolic ref can move, so it is always read again.
    for _ in range(2):
        r.c.get(r.url, headers=r.lease, params={"path": "big.txt", "ref": "feature/x"})
    assert len(r.calls) == 3
    old = code_routes.time.monotonic()
    monkeypatch.setattr(code_routes, "time", SimpleNamespace(monotonic=lambda: old + 600))
    r.c.get(r.url, headers=r.lease, params={"path": "big.txt"})
    assert len(r.calls) == 4


def test_invalid_answer_from_gitea(reader, monkeypatch):
    r = reader.start("team/app")

    class Broken(Response):
        def json(self):
            raise ValueError("not json")

    original = code_routes.httpx.Client.get
    monkeypatch.setattr(code_routes.httpx.Client, "get",
                        lambda self, url, **k: original(self, url, **k) if "/branches/" in url else Broken(200))
    assert r.c.get(r.url, headers=r.lease).status_code == 502


# --- finishing tasks


def test_board_placement_creates_the_next_occurrence(board):
    b = board
    task = new_task(b)
    assert b.c.put(f"{b.base}/tasks/{task}/repeat", json={"frequency": "weekly"}).status_code == 200
    r = b.c.put(f"{b.base}/tasks/{task}/board-placement", json={"from_status": "backlog", "status": "done"})
    assert r.status_code == 200, r.text
    assert b.c.get(f"{b.base}/tasks/{task}/repeat").json()["successor"]


def test_bulk_finishes_a_parent_with_its_subtasks(board):
    b = board
    parent, child, later = new_task(b, "Parent"), new_task(b, "Child"), new_task(b, "Later")
    assert b.c.put(f"{b.base}/tasks/{child}/relations", json={"parent_id": parent, "prerequisites": []}).status_code == 200
    assert b.c.put(f"{b.base}/tasks/{later}/relations", json={"prerequisites": [parent]}).status_code == 200
    bulk = b.base + "/tasks/bulk"
    # Without the subtask the parent is refused, and nothing changes.
    refused = b.c.post(bulk, json={"task_ids": [later, parent], "status": "done"})
    assert refused.status_code == 409 and refused.json()["detail"]["task"] == "PP-0001"
    assert b.c.post(bulk, json={"task_ids": [later, parent, child], "status": "done"}).json() == {"updated": 3}
    assert {row["status"] for row in b.c.get(b.base + "/tasks").json()} == {"done"}


@pytest.mark.parametrize("due,frequency,today,expected", [
    ("2026-12-07", "weekly", "2026-12-09", "2026-12-14"),  # late: the next Monday, not a Wednesday
    ("2026-12-07", "weekly", "2026-12-14", "2026-12-21"),
    ("2026-12-07", "weekly", "2026-12-01", "2026-12-14"),  # early: one step after the planned date
    ("2026-12-01", "daily", "2026-12-20", "2026-12-21"),
    ("2026-01-31", "monthly", "2026-02-03", "2026-02-28"),
    ("2026-01-31", "monthly", "2026-03-02", "2026-03-31"),
])
def test_repeating_task_keeps_its_rhythm(due, frequency, today, expected):
    start = date.fromisoformat(due)
    assert recurrence.next_after(start, frequency, start.day, date.fromisoformat(today)) == date.fromisoformat(expected)


def test_schedules_use_the_workspace_date(board, monkeypatch):
    seen = []
    monkeypatch.setattr(clock, "today", lambda now=None: date(2026, 12, 25))
    monkeypatch.setattr(recurring_worker, "SCHEDULE_CLAIM", SimpleNamespace())

    class Session:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def begin(self): return self
        def scalar(self, statement, values): seen.append(values["due_date"])

    assert recurring_worker.process_one(factory=lambda: Session) is False
    assert seen == [date(2026, 12, 25)]


# --- bounded lists


def test_lists_and_stored_rows_are_bounded(board, monkeypatch):
    b = board
    for path in ("/api/v1/workspaces", b.base + "/repositories", b.ws + "/portfolio"):
        assert b.c.get(path).status_code == 200
        assert b.c.get(path, params={"limit": 501}).status_code == 422
    monkeypatch.setattr(planning_routes, "MAX_TEMPLATES", 1)
    template = {"name": "A", "tasks": [{"title": "x"}]}
    assert [b.c.post(b.ws + "/templates", json=template).status_code for _ in range(2)] == [201, 409]


def test_managed_membership_is_recorded(board):
    b = board
    agent(b)
    with core.session_factory()() as db:
        assert db.scalar(select(Membership.role).where(Membership.subject == "worker")) == "member"
    assert workspaces.is_delegated("worker") is False


# --- the web server in front of the API


def test_web_server_passes_the_real_address_and_security_headers():
    root = Path(__file__).resolve().parents[3]
    config = (root / "apps/web/nginx.conf").read_text(encoding="utf-8")
    server = config.split("server {", 1)[1]
    # An add_header in a location replaces those of the server, so every location must bring the full set itself.
    outside, *locations = server.split("location ")
    assert len(locations) == 4 and "add_header" not in outside
    for location in locations:
        assert "include /etc/nginx/security-headers.conf;" in location
        assert "add_header Strict-Transport-Security $strict_transport_security always;" in location
    api = next(location for location in locations if location.startswith("/api/"))
    assert "proxy_set_header X-Forwarded-For $remote_addr;" in api
    command = (root / "apps/backend/Dockerfile").read_text(encoding="utf-8")
    assert "--proxy-headers" in command and "FORWARDED_ALLOW_IPS=127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16" in command


def test_api_believes_the_forwarded_address_only_from_its_own_proxy():
    import asyncio
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
    seen = []

    async def endpoint(scope, receive, send):
        seen.append(scope["client"][0])

    wrapped = ProxyHeadersMiddleware(endpoint, trusted_hosts="127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16")
    for sender in ("172.18.0.5", "198.51.100.4"):
        scope = {"type": "http", "scheme": "http", "client": (sender, 1), "headers": [(b"x-forwarded-for", b"203.0.113.7")]}
        asyncio.run(wrapped(scope, None, None))
    assert seen == ["203.0.113.7", "198.51.100.4"]


def test_example_environment_has_no_usable_password():
    example = (Path(__file__).resolve().parents[3] / ".env.example").read_text(encoding="utf-8")
    values = dict(line.split("=", 1) for line in example.splitlines() if "=" in line and not line.startswith("#"))
    for name in ("POSTGRES_PASSWORD", "POSTGRES_RUNTIME_PASSWORD", "DATABASE_URL", "RUNTIME_DATABASE_URL"):
        assert values[name] == "", name
