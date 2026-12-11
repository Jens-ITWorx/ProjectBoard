from test_core_api import client
from projectboard import core,ux_routes

def test_workspace_search(client,monkeypatch):
    c,wid=client
    monkeypatch.setattr(ux_routes,"session_factory",core.session_factory)
    w=f"/api/v1/workspaces/{wid}"
    p=c.post(w+"/projects",json={"name":"Searchable project","key":"UX"}).json()
    t=c.post(f"/api/v1/projects/{p['id']}/tasks",json={"title":"Searchable task"}).json()
    result=c.get(w+"/search",params={"q":"Searchable"})
    assert result.status_code==200
    assert {x["id"] for x in result.json()}=={p["id"],t["id"]}
    assert c.get(w+"/search",params={"q":"%_"}).json()==[]
    assert c.get(w+"/search",params={"q":"x"}).status_code==422

    base=f"/api/v1/projects/{p['id']}/tasks"
    second=c.post(base,json={"title":"Second task"}).json()
    assert c.put(base+"/"+second["id"]+"/board-position",json={"direction":-1}).json()["moved"]
    rows={x["id"]:x for x in c.get(base).json()}
    assert rows[second["id"]]["board_position"]==0
    assert rows[t["id"]]["board_position"]==1
    assert c.put(base+"/"+second["id"]+"/board-position",json={"direction":5}).status_code==422


def test_board_placement_persists_exact_position(client, monkeypatch):
    c, wid = client
    monkeypatch.setattr(ux_routes, "session_factory", core.session_factory)
    workspace = f"/api/v1/workspaces/{wid}"
    project = c.post(workspace + "/projects", json={"name": "Board", "key": "BR"}).json()
    base = f"/api/v1/projects/{project['id']}/tasks"
    first, second, dragged = [c.post(base, json={"title": title}).json()["id"] for title in ("First", "Second", "Dragged")]
    placement = f"{base}/{dragged}/board-placement"

    def place(previous, status, before=None):
        return c.put(placement, json={"from_status": previous, "status": status, "before_task_id": before})

    def order(status):
        rows = [task for task in c.get(base).json() if task["status"] == status]
        return [task["id"] for task in sorted(rows, key=lambda task: (
            task["board_position"] is None, task["board_position"] or 0, task["key"],
        ))]

    assert place("backlog", "backlog", second).status_code == 200
    assert order("backlog") == [first, dragged, second]
    assert c.put(f"{base}/{first}", json={"title": "First", "status": "ready"}).status_code == 200
    assert place("backlog", "ready", first).status_code == 200
    assert order("ready") == [dragged, first]
    assert place("backlog", "ready").status_code == 409
    assert place("ready", "ready", second).status_code == 409
    other = c.post(workspace + "/projects", json={"name": "Other board", "key": "OB"}).json()
    outside = c.post(f"/api/v1/projects/{other['id']}/tasks", json={"title": "Other"}).json()["id"]
    assert place("ready", "backlog", outside).status_code == 409
    assert c.put(f"{base}/{dragged}/relations", json={"blocker": "Waiting for approval"}).status_code == 200
    assert place("ready", "verification").status_code == 409
    assert place("ready", "ready").status_code == 200
    assert order("ready") == [first, dragged]
