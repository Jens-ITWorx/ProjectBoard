from uuid import UUID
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
    assert c.get(w+"/search",params={"q":"x"}).json()==[]  # PB-1406: one character only matches a task number in a project

    base=f"/api/v1/projects/{p['id']}/tasks"
    second=c.post(base,json={"title":"Second task"}).json()
    assert c.put(base+"/"+second["id"]+"/board-position",json={"direction":-1}).json()["moved"]
    rows={x["id"]:x for x in c.get(base).json()}
    assert rows[second["id"]]["board_position"]<rows[t["id"]]["board_position"]
    assert c.put(base+"/"+second["id"]+"/board-position",json={"direction":5}).status_code==422


def test_board_drop_places_a_task_before_another(client,monkeypatch):
    c,wid=client
    monkeypatch.setattr(ux_routes,"session_factory",core.session_factory)
    p=c.post(f"/api/v1/workspaces/{wid}/projects",json={"name":"Board","key":"BD"}).json()
    base=f"/api/v1/projects/{p['id']}/tasks"
    a,b,d=(c.post(base,json={"title":n}).json() for n in ("A","B","D"))
    order=lambda:[x["title"] for x in sorted((x for x in c.get(base).json() if x["status"]=="backlog"),key=lambda x:(x["board_position"] is None,x["board_position"] or 0,x["key"]))]
    assert c.put(f"{base}/{d['id']}/board-position",json={"before":a["id"]}).json()["moved"]
    assert order()==["D","A","B"]
    assert c.put(f"{base}/{d['id']}/board-position",json={"before":None}).json()["moved"]
    assert order()==["A","B","D"]
    assert c.put(f"{base}/{a['id']}/board-position",json={"before":a["id"]}).status_code==422
    assert c.put(f"{base}/{a['id']}/board-position",json={}).status_code==422
    other=c.post(base,json={"title":"Ready one"}).json()
    c.put(f"{base}/{other['id']}",json={**other,"status":"ready"})
    assert c.put(f"{base}/{a['id']}/board-position",json={"before":other["id"]}).status_code==409


def test_board_move_writes_only_the_moved_task(client,monkeypatch):
    """PB-1203: once a column is spaced out, a move updates one row; a full column of midpoints is respaced once."""
    from sqlalchemy import event
    from projectboard.core import BOARD_GAP
    c,wid=client
    monkeypatch.setattr(ux_routes,"session_factory",core.session_factory)
    p=c.post(f"/api/v1/workspaces/{wid}/projects",json={"name":"Lean","key":"LN"}).json()
    base=f"/api/v1/projects/{p['id']}/tasks"
    tasks=[c.post(base,json={"title":f"T{i}"}).json() for i in range(20)]
    by_title=lambda:[x["title"] for x in sorted((x for x in c.get(base).json() if x["status"]=="backlog"),key=lambda x:(x["board_position"] is None,x["board_position"] or 0,x["key"]))]
    engine=core.session_factory().kw["bind"]
    writes=[]
    def count(conn,cursor,statement,params,context,many):
        if statement.lstrip().upper().startswith("UPDATE TASK"):writes.append(len(params) if many else 1)
    event.listen(engine,"before_cursor_execute",count)
    try:
        move=lambda t,before:c.put(f"{base}/{t['id']}/board-position",json={"before":before["id"] if before else None})
        assert move(tasks[19],tasks[0]).json()["moved"]  # first move in a never-placed column spaces it out
        assert sum(writes)==20
        writes.clear()
        assert move(tasks[5],tasks[1]).json()["moved"]
        assert sum(writes)==1
        writes.clear()
        assert c.put(f"{base}/{tasks[7]['id']}/board-position",json={"direction":-1}).json()["moved"]
        assert sum(writes)==1
        writes.clear()
        assert move(tasks[3],None).json()["moved"]
        assert sum(writes)==1
        expected=["T19","T0","T5","T1","T2","T4","T7","T6"]+[f"T{i}" for i in range(8,19)]+["T3"]
        assert by_title()==expected
        # No gap left between neighbours: the column is spaced out once, in one request.
        from projectboard.core_models import Task
        from sqlalchemy import update
        with core.session_factory()() as db,db.begin():
            for n,t in enumerate(tasks[:3]):db.execute(update(Task).where(Task.id==UUID(t["id"])).values(board_position=n-1_000_000))
        writes.clear()
        assert move(tasks[19],tasks[1]).json()["moved"]
        assert sum(writes)>1 and by_title()[:4]==["T0","T19","T1","T2"]
        writes.clear()
        assert move(tasks[8],tasks[1]).json()["moved"]
        assert sum(writes)==1
    finally:
        event.remove(engine,"before_cursor_execute",count)
    # A status change puts the card at the bottom of a placed column, so the next move needs no respace.
    done=c.put(f"{base}/{tasks[10]['id']}",json={**tasks[10],"status":"ready"}).json()
    assert done["board_position"] is None  # ready had no placed cards yet
    back=c.put(f"{base}/{tasks[10]['id']}",json={**tasks[10],"status":"backlog"}).json()
    assert back["board_position"]==max(x["board_position"] for x in c.get(base).json() if x["status"]=="backlog")
    assert by_title()[-1]=="T10"


def test_board_slot():
    from projectboard.ux_routes import board_slot
    from projectboard.core import BOARD_GAP
    assert board_slot(["a"],{"a":None},"a")==0
    assert board_slot(["a","b"],{"a":None,"b":0},"a")==-BOARD_GAP
    assert board_slot(["b","a"],{"a":None,"b":0},"a")==BOARD_GAP
    assert board_slot(["b","a","c"],{"a":None,"b":0,"c":10},"a")==5
    assert board_slot(["b","a","c"],{"a":None,"b":4,"c":5},"a") is None
    assert board_slot(["b","a","c"],{"a":0,"b":None,"c":5},"a") is None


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
