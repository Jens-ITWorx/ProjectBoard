"""PB-1407: your own work is not unread, and quick edits of one task read as one entry."""
from datetime import datetime, timedelta, timezone
from uuid import UUID

from test_core_api import client  # noqa: F401  (fixture)
from projectboard import core, dashboard, ux_routes
from projectboard.context_changes import ContextChange
from projectboard.models import Membership

NOW = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)


def test_own_changes_are_not_unread_and_quick_edits_merge(client, monkeypatch):  # noqa: F811
    c, wid = client
    for module in (ux_routes, dashboard):
        monkeypatch.setattr(module, "session_factory", core.session_factory)
    p = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Lezen", "key": "LZ"}).json()
    t = c.post(f"/api/v1/projects/{p['id']}/tasks", json={"title": "Factuur"}).json()
    pid, tid = UUID(p["id"]), t["id"]
    task = {"id": tid, "project_id": p["id"], "number": 1, "title": "Factuur", "status": "backlog", "priority": "normal"}
    with core.session_factory()() as db, db.begin():
        db.query(ContextChange).delete()  # the SQLite fixture records nothing itself; start from a clean log
        db.add(Membership(workspace_id=UUID(wid), subject="bob", role="member", display_name="Bob Janssens"))
        rows = [
            # alice works alone: created, then moved twice. None of it is news to her.
            ("task", "INSERT", task, "alice", 0),
            ("task", "UPDATE", {**task, "status": "in_progress"}, "alice", 1),
            ("task", "UPDATE", {**task, "status": "in_progress", "board_position": 5}, "alice", 2),
            # bob changes status and then the assignee within a minute: one item for alice.
            ("task", "UPDATE", {**task, "status": "review"}, "bob", 30),
            ("task_plan", "INSERT", {"task_id": tid, "assignee": None}, "bob", 30),
            ("task_plan", "UPDATE", {"task_id": tid, "assignee": "bob"}, "bob", 31),
        ]
        for i, (entity, op, record, actor, minute) in enumerate(rows):
            db.add(ContextChange(seq=3000 + i, project_id=pid, entity=entity, operation=op, record=record, actor=actor, recorded_at=NOW + timedelta(minutes=minute)))

    unread = c.get(f"/api/v1/projects/{p['id']}/notifications").json()
    assert unread["unread"] == 1 and unread["more"] is False
    assert sorted(unread["events"][0]["seqs"]) == [3003, 3004, 3005]

    events = c.get(f"/api/v1/projects/{p['id']}/activity").json()["events"]
    bob, alice = events[0], events[1]
    assert bob["actor"]["name"] == "Bob Janssens" and bob["entity"] == "task" and bob["operation"] == "update" and bob["unread"] is True
    assert bob["changes"] == [{"field": "assignee", "from": None, "to": "Bob Janssens"}, {"field": "status", "from": "in_progress", "to": "review"}]
    # alice's create and edits merge too (the board move is bookkeeping) and are not unread for her.
    assert alice["operation"] == "insert" and alice["unread"] is False and sorted(alice["seqs"]) == [3000, 3001]
    # PB-1423: a creation reads as one line; the status set right after it is not listed as a change.
    assert alice["changes"] == []
    assert len(events) == 2

    # The overview shows the same readable, merged entries, with the project.
    recent = c.get(f"/api/v1/workspaces/{wid}/dashboard").json()["activity"]
    assert [(a["actor"]["name"], a["operation"], a["project"]) for a in recent] == [("Bob Janssens", "update", "Lezen"), ("alice", "insert", "Lezen")]
    assert recent[0]["changes"] == bob["changes"] and recent[0]["task"]["key"] == "LZ-0001"
