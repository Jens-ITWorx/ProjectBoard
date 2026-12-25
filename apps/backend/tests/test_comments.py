"""PB-1415: two members discuss a task; comments carry names, only the author deletes, and they show in activity."""
from datetime import datetime, timezone
from uuid import UUID

from test_core_api import client  # noqa: F401  (fixture)
from projectboard import comments, core, ux_routes
from projectboard.auth import identity
from projectboard.context_changes import ContextChange
from projectboard.main import app
from projectboard.models import Membership


def test_two_members_discuss_a_task(client, monkeypatch):  # noqa: F811
    c, wid = client
    for module in (comments, ux_routes):
        monkeypatch.setattr(module, "session_factory", core.session_factory)
    with core.session_factory()() as db, db.begin():
        db.add(Membership(workspace_id=UUID(wid), subject="bob", role="member", display_name="Bob Janssens"))
        db.query(Membership).filter_by(subject="alice").update({"display_name": "Alice Peeters"})
    p = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Praten", "key": "PR"}).json()
    t = c.post(f"/api/v1/projects/{p['id']}/tasks", json={"title": "Offerte"}).json()
    url = f"/api/v1/projects/{p['id']}/tasks/{t['id']}/comments"

    first = c.post(url, json={"body": "Kun jij **vrijdag** bellen?"})
    assert first.status_code == 201 and first.json()["author"]["name"] == "Alice Peeters" and first.json()["own"] is True
    assert c.post(url, json={"body": "   "}).status_code == 422
    app.dependency_overrides[identity] = lambda: "bob"
    reply = c.post(url, json={"body": "Ja, doe ik."}).json()
    thread = c.get(url).json()
    assert [(x["author"]["name"], x["body"], x["own"]) for x in thread] == [
        ("Alice Peeters", "Kun jij **vrijdag** bellen?", False), ("Bob Janssens", "Ja, doe ik.", True)]
    # Only the author deletes their comment.
    assert c.delete(f"{url}/{first.json()['id']}").status_code == 403
    app.dependency_overrides[identity] = lambda: "alice"
    assert c.delete(f"{url}/{reply['id']}").status_code == 403
    assert c.delete(f"{url}/{first.json()['id']}").status_code == 204
    assert [x["body"] for x in c.get(url).json()] == ["Ja, doe ik."]

    # The change log (a trigger on PostgreSQL; written here by hand) turns bob's comment into news for alice.
    with core.session_factory()() as db, db.begin():
        db.query(ContextChange).delete()
        db.add(ContextChange(seq=5000, project_id=UUID(p["id"]), entity="task_comment", operation="INSERT",
                             record={"id": reply["id"], "task_id": t["id"], "body": "Ja, doe ik."}, actor="bob",
                             recorded_at=datetime(2026, 12, 11, 9, tzinfo=timezone.utc)))
    event = c.get(f"/api/v1/projects/{p['id']}/activity").json()["events"][0]
    assert (event["entity"], event["label"], event["task"]["key"], event["actor"]["name"]) == ("task_comment", "Ja, doe ik.", "PR-0001", "Bob Janssens")
    assert c.get(f"/api/v1/projects/{p['id']}/notifications").json()["unread"] == 1
