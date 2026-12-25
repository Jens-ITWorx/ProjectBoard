"""PB-1402: members, roles and invitations without SQL."""
from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest
from test_core_api import client  # noqa: F401  (fixture)
from projectboard import core, member_routes, planning_routes, request_context, verification_routes
from projectboard.auth import identity
from projectboard.main import app
from projectboard.models import Invitation


def act_as(subject, name=None):
    def override():
        request_context.remember(subject, name)
        return subject
    app.dependency_overrides[identity] = override


@pytest.fixture
def c(client, monkeypatch):  # noqa: F811
    for module in (member_routes, planning_routes, verification_routes):
        monkeypatch.setattr(module, "session_factory", core.session_factory)
    test_client, wid = client
    act_as("alice")
    return test_client, f"/api/v1/workspaces/{wid}"


def roles(c, w):
    return {m["subject"]: m["role"] for m in c.get(w + "/planning-members").json()}


def test_owner_adds_changes_and_removes_members(c):
    c, w = c
    assert c.post(w + "/members", json={"subject": "bob", "role": "member"}).status_code == 201
    assert c.post(w + "/members", json={"subject": "bob"}).status_code == 409
    assert c.put(w + "/members/bob", json={"role": "admin"}).status_code == 200
    assert roles(c, w) == {"alice": "owner", "bob": "admin"}
    assert c.put(w + "/members/bob", json={"role": "boss"}).status_code == 422
    assert c.delete(w + "/members/bob").status_code == 204
    assert c.delete(w + "/members/bob").status_code == 404
    assert roles(c, w) == {"alice": "owner"}


def test_subjects_with_slashes_work_in_the_path(c):
    c, w = c
    assert c.post(w + "/members", json={"subject": "https://idp.example/users/7"}).status_code == 201
    assert c.put(w + "/members/https://idp.example/users/7", json={"role": "viewer"}).status_code == 200
    assert c.delete(w + "/members/https://idp.example/users/7").status_code == 204


def test_the_last_owner_stays(c):
    c, w = c
    assert c.put(w + "/members/alice", json={"role": "admin"}).status_code == 409
    assert c.delete(w + "/members/alice").status_code == 409
    c.post(w + "/members", json={"subject": "bob", "role": "owner"})
    assert c.put(w + "/members/alice", json={"role": "admin"}).status_code == 200  # bob is still owner
    act_as("bob")
    assert c.delete(w + "/members/bob").status_code == 409  # bob is now the only owner


def test_admins_cannot_touch_owners_and_members_cannot_manage(c):
    c, w = c
    c.post(w + "/members", json={"subject": "bob", "role": "admin"})
    c.post(w + "/members", json={"subject": "carol", "role": "member"})
    act_as("bob")
    assert c.post(w + "/members", json={"subject": "dave", "role": "owner"}).status_code == 403
    assert c.post(w + "/invitations", json={"role": "owner"}).status_code == 403
    assert c.put(w + "/members/alice", json={"role": "member"}).status_code == 403
    assert c.delete(w + "/members/alice").status_code == 403
    assert c.put(w + "/members/carol", json={"role": "viewer"}).status_code == 200
    act_as("carol")
    assert c.post(w + "/members", json={"subject": "dave"}).status_code == 403
    assert c.get(w + "/invitations").status_code == 403
    assert c.delete(w + "/members/carol").status_code == 204  # anyone may leave


def test_invitation_binds_on_first_sign_in_once(c):
    c, w = c
    created = c.post(w + "/invitations", json={"role": "admin", "label": "Bob"})
    assert created.status_code == 201
    token = created.json()["token"]
    listed = c.get(w + "/invitations").json()
    assert [i["label"] for i in listed] == ["Bob"] and "token" not in listed[0]

    act_as("bob-sub", "Bob Peeters")
    preview = c.post("/api/v1/invitations/preview", json={"token": token}).json()
    assert preview["workspace"] == "Test" and preview["role"] == "admin" and preview["member"] is False
    accepted = c.post("/api/v1/invitations/accept", json={"token": token})
    assert accepted.status_code == 200 and accepted.json()["role"] == "admin"
    act_as("alice")
    members = {m["subject"]: m for m in c.get(w + "/planning-members").json()}
    assert members["bob-sub"]["role"] == "admin" and members["bob-sub"]["name"] == "Bob Peeters"
    assert c.get(w + "/invitations").json() == []

    act_as("eve")  # a used link is worth nothing
    assert c.post("/api/v1/invitations/accept", json={"token": token}).status_code == 404
    assert c.post("/api/v1/invitations/preview", json={"token": token}).status_code == 404
    assert c.post("/api/v1/invitations/accept", json={"token": "x" * 43}).status_code == 404


def test_expired_and_revoked_invitations_do_not_work(c):
    c, w = c
    old = c.post(w + "/invitations", json={}).json()
    revoked = c.post(w + "/invitations", json={}).json()
    with core.session_factory()() as db, db.begin():
        db.get(Invitation, UUID(old["id"])).expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    assert {i["id"]: i["expired"] for i in c.get(w + "/invitations").json()} == {old["id"]: True, revoked["id"]: False}
    assert c.delete(w + "/invitations/" + revoked["id"]).status_code == 204
    act_as("bob")
    for token in (old["token"], revoked["token"]):
        assert c.post("/api/v1/invitations/accept", json={"token": token}).status_code == 404
    with core.session_factory()() as db:  # only a hash is stored
        assert all(old["token"] not in (i.token_hash, i.label) for i in db.query(Invitation))


def test_accepting_as_an_existing_member_keeps_the_role(c):
    c, w = c
    token = c.post(w + "/invitations", json={"role": "viewer"}).json()["token"]
    assert c.post("/api/v1/invitations/preview", json={"token": token}).json()["member"] is True
    assert c.post("/api/v1/invitations/accept", json={"token": token}).json()["role"] == "owner"
    assert roles(c, w) == {"alice": "owner"}


def test_an_added_admin_can_review_evidence(c):
    """Acceptance: a second person can be added and review evidence without SQL."""
    c, w = c
    p = c.post(w + "/projects", json={"name": "Review", "key": "RV"}).json()
    base = f"/api/v1/projects/{p['id']}/tasks"
    t = c.post(base, json={"title": "Betaalpagina"}).json()
    criterion = c.post(f"{base}/{t['id']}/criteria", json={"description": "Werkt op mobiel", "required": True}).json()
    evidence = c.post(f"{base}/{t['id']}/criteria/{criterion['id']}/evidence", json={"kind": "manual", "reference": "Getest op Pixel 8"}).json()
    review = f"{base}/{t['id']}/evidence/{evidence['id']}/reviews"
    token = c.post(w + "/invitations", json={"role": "admin", "label": "Bob"}).json()["token"]
    act_as("bob")
    c.post("/api/v1/invitations/accept", json={"token": token})
    act_as("alice")  # with a second reviewer, alice may no longer review her own evidence
    assert c.post(review, json={"decision": "approved", "note": "ok"}).status_code == 403
    act_as("bob")
    assert c.post(review, json={"decision": "approved", "note": "Gecontroleerd"}).status_code in (200, 201)
