"""PB-1602: server filters, saved views, conflict guards and atomic board moves."""
from test_core_api import client  # noqa: F401
from projectboard import comments, core, planning_routes, ux_routes


def setup(client, monkeypatch):
    c, wid = client
    for module in (comments, planning_routes, ux_routes):
        monkeypatch.setattr(module, "session_factory", core.session_factory)
    w = f"/api/v1/workspaces/{wid}"
    p = c.post(w + "/projects", json={"name": "Planning", "key": "PL"}).json()
    return c, w, f"/api/v1/projects/{p['id']}/tasks", p["id"]


def test_move_preserves_concurrent_edit_and_rejects_stale_status(client, monkeypatch):
    c, w, base, pid = setup(client, monkeypatch)
    row = c.post(base, json={"title": "Original"}).json()
    url = base + "/" + row["id"]
    move = url + "/board-position"
    assert c.put(url, json={"title": "Edited", "description": "Notes", "priority": "high", "status": "backlog"}).status_code == 200
    command = {"status": "in_progress", "expected_status": "backlog", "before": None}
    assert c.put(move, json=command).status_code == 200
    current = c.get(base).json()[0]
    assert [current[k] for k in ("title", "description", "priority", "status")] == ["Edited", "Notes", "high", "in_progress"]
    assert c.put(move, json=command).status_code == 409
    wrong = c.post(base, json={"title": "Still in backlog"}).json()
    assert c.put(move, json={"status": "ready", "expected_status": "in_progress", "before": wrong["id"]}).status_code == 409
    assert c.get(base).json()[0]["status"] == "in_progress"
    c.put(url + "/relations", json={"blocker": "Not yet", "prerequisites": []})
    assert c.put(move, json={"status": "done", "expected_status": "in_progress", "before": None}).status_code == 409
    assert c.get(base).json()[0]["status"] == "in_progress"


def test_filters_match_before_page_and_round_trip(client, monkeypatch):
    c, w, base, pid = setup(client, monkeypatch)
    c.post(base, json={"title": "Other"})
    row = c.post(base, json={"title": "Late", "due_date": "2022-01-01", "status": "inbox"}).json()
    url = base + "/" + row["id"]
    c.put(url + "/relations", json={"blocker": "Wait", "prerequisites": []})
    for only in ("blocked", "overdue", "open"):
        query = {"only": only, "project": pid, "status": "inbox", "compact": True}
        result = c.get(w + "/planning", params=query).json()
        assert [x["id"] for x in result["tasks"]] == [row["id"]]
        assert "description" not in result["tasks"][0]
        assert c.get(w + "/planning", params={**query, "offset": 1}).json()["tasks"] == []
    view = {"mode": "all", "project": pid, "only": "overdue", "name": "Late tasks"}
    assert c.post(w + "/saved-views", json=view).status_code == 201
    restored = c.get(w + "/saved-views").json()[0]
    assert all(restored[k] == v for k, v in view.items())


def test_plan_conflict_preserves_new_deadline(client, monkeypatch):
    c, w, base, pid = setup(client, monkeypatch)
    row = c.post(base, json={"title": "My task"}).json()
    url = base + "/" + row["id"] + "/plan"
    original = c.get(url).json()
    edit = {"due_date": "2027-01-01", "expected": original}
    assert c.put(url, json=edit).status_code == 200
    assert c.put(url, json={**edit, "due_date": None}).status_code == 409
    assert c.get(url).json()["due_date"] == "2027-01-01"

def test_completed_today_needs_transition(client, monkeypatch):
    from uuid import UUID
    from projectboard.context_changes import ContextChange
    c, w, base, pid = setup(client, monkeypatch)
    row = c.post(base, json={"title": "Finished"}).json()
    assert c.put(base+"/"+row["id"], json={**row, "status": "done"}).status_code == 200
    with core.session_factory()() as db, db.begin():
        for seq, status in enumerate(["ready","done","done"], 1):
            db.add(ContextChange(seq=seq, project_id=UUID(pid), entity="task", operation="UPDATE",
                                 record={"id": row["id"], "status": status}))
    assert [r["id"] for r in c.get(w+"/completed-today").json()] == [row["id"]]


def test_cards_carry_counts_and_an_archived_board_stays_readable(client, monkeypatch):
    """PB-1702: what a card shows besides its title, and the board of a project that was put away."""
    c, w, base, pid = setup(client, monkeypatch)
    row = c.post(base, json={"title": "Counted"}).json()
    plain = c.post(base, json={"title": "Plain"}).json()
    url = base + "/" + row["id"]
    first = c.post(url + "/checklist", json={"title": "One"}).json()
    assert c.post(url + "/checklist", json={"title": "Two"}).is_success
    assert c.put(f"{url}/checklist/{first['id']}", json={"title": "One", "done": True}).is_success
    assert c.post(url + "/comments", json={"body": "Looks good"}).is_success
    rows = {x["id"]: x for x in c.get(w + "/planning", params={"compact": True}).json()["tasks"]}
    shown = ("checklist_done", "checklist_total", "comments")
    assert [rows[row["id"]][k] for k in shown] == [1, 2, 1]
    assert [rows[plain["id"]][k] for k in shown] == [0, 0, 0]
    project = next(p for p in c.get(w + "/projects").json() if p["id"] == pid)
    body = {k: project[k] for k in ("name", "description")} | {"status": "archived"}
    assert c.put(f"/api/v1/projects/{pid}", json=body).is_success
    assert c.get(w + "/planning").json()["tasks"] == []
    assert len(c.get(w + "/planning", params={"project": pid}).json()["tasks"]) == 2


def test_open_board_leaves_finished_work_for_later(client, monkeypatch):
    """M15: the board asks for open cards with only=open and for finished ones separately."""
    c, w, base, pid = setup(client, monkeypatch)
    open_row = c.post(base, json={"title": "Open"}).json()
    finished = c.post(base, json={"title": "Dropped"}).json()
    drop = {"status": "cancelled", "expected_status": finished["status"], "before": None}
    assert c.put(base + "/" + finished["id"] + "/board-position", json=drop).status_code == 200
    query = {"mode": "all", "project": pid, "compact": True, "limit": 500}
    assert {x["id"] for x in c.get(w + "/planning", params=query).json()["tasks"]} == {open_row["id"], finished["id"]}
    opened = c.get(w + "/planning", params={**query, "only": "open"}).json()
    assert [x["id"] for x in opened["tasks"]] == [open_row["id"]]
    assert opened["has_more"] is False
