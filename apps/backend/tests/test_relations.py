"""PB-1203: relation updates validate only the requested ids and detect cycles in the database."""
from sqlalchemy import event
from test_core_api import client  # noqa: F401  (fixture)
from projectboard import core


def setup(c, wid, count=6):
    p = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Rel", "key": "RL"}).json()
    base = f"/api/v1/projects/{p['id']}/tasks"
    tasks = [c.post(base, json={"title": f"T{i}"}).json() for i in range(count)]
    rel = lambda t, **body: c.put(f"{base}/{t['id']}/relations", json={"prerequisites": [], "parent_id": None, "blocker": None, **body})  # noqa: E731
    return p, tasks, rel


def test_cycles_and_scope(client):  # noqa: F811
    c, wid = client
    p, (a, b, d, e, f, g), rel = setup(c, wid)
    # prerequisites: a needs b, b needs d; d needing a would close the loop
    assert rel(a, prerequisites=[b["id"]]).status_code == 200
    assert rel(b, prerequisites=[d["id"]]).status_code == 200
    assert rel(d, prerequisites=[a["id"]]).status_code == 409
    assert rel(d, prerequisites=[d["id"]]).status_code == 409
    assert rel(d, prerequisites=[e["id"], f["id"]]).status_code == 200
    # replacing a's own prerequisites is not a cycle with its old edges
    assert rel(a, prerequisites=[e["id"]]).status_code == 200
    assert rel(b, prerequisites=[a["id"]]).status_code == 200  # a no longer needs b
    # parents: e under f, f under g; g under e loops
    assert rel(e, parent_id=f["id"]).status_code == 200
    assert rel(f, parent_id=g["id"]).status_code == 200
    assert rel(g, parent_id=e["id"]).status_code == 409
    assert rel(g, parent_id=g["id"]).status_code == 409
    assert rel(e, parent_id=g["id"]).status_code == 200  # moving e up is fine
    # ids from another project or unknown ids are refused
    other = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Other", "key": "OT"}).json()
    stranger = c.post(f"/api/v1/projects/{other['id']}/tasks", json={"title": "X"}).json()
    assert rel(a, prerequisites=[stranger["id"]]).status_code == 422
    assert rel(a, parent_id=stranger["id"]).status_code == 422
    assert rel(a, prerequisites=["00000000-0000-0000-0000-000000000000"]).status_code == 422
    details = c.get(f"/api/v1/projects/{p['id']}/tasks/{a['id']}/details").json()
    assert [x["key"] for x in details["prerequisite_tasks"]] == ["RL-0004"]


def test_relation_update_does_not_load_the_project(client):  # noqa: F811
    c, wid = client
    p, tasks, rel = setup(c, wid, 60)
    engine = core.session_factory().kw["bind"]
    selects = []

    def spy(conn, cursor, statement, params, context, many):
        selects.append(statement)

    event.listen(engine, "before_cursor_execute", spy)
    try:
        assert rel(tasks[0], prerequisites=[tasks[1]["id"], tasks[2]["id"]], parent_id=tasks[3]["id"]).status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", spy)
    # No statement may select every task of the project: each task query is filtered by id or walks from given ids.
    full_scans = [s for s in selects if "FROM task" in s and "task.project_id = ?" in s and "task.id" not in s.split("WHERE", 1)[-1]]
    assert not full_scans, full_scans
    assert len(selects) < 20
