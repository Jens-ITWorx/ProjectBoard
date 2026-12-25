from test_core_api import client
from projectboard import core,planning_routes

def test_planning_workflow(client,monkeypatch):
    c,wid=client
    monkeypatch.setattr(planning_routes,"session_factory",core.session_factory)
    w=f"/api/v1/workspaces/{wid}"
    p=c.post(w+"/projects",json={"name":"Planning","key":"PL"}).json()
    base=f"/api/v1/projects/{p['id']}"
    t=c.post(base+"/tasks",json={"title":"Priority task","priority":"critical"}).json()
    m=c.post(base+"/milestones",json={"name":"Release","due_date":"2027-01-01"})
    assert m.status_code==201
    mid=m.json()["id"]
    assert c.put(base+"/tasks/"+t["id"]+"/plan",json={"assignee":"alice","milestone_id":mid,"due_date":"2027-01-01"}).status_code==200
    assert c.get(w+"/planning?mode=mine").json()["tasks"][0]["id"]==t["id"]
    assert c.get(w+"/planning?mode=focus").json()["tasks"][0]["id"]==t["id"]
    assert c.get(base+"/roadmap").json()[0]["tasks"][0]["id"]==t["id"]
    assert c.put(base+"/milestones/"+mid,json={"name":"Updated"}).status_code==200
    assert c.put(base+"/tasks/"+t["id"]+"/plan",json={"assignee":"unknown"}).status_code==403
    template=c.post(w+"/templates",json={"name":"Bundle","tasks":[{"title":"Another task"}]})
    assert template.status_code==201
    assert c.post(base+"/templates/"+template.json()["id"]+"/apply").status_code==201
    assert len(c.get(w+"/templates").json())==1
    assert c.get(w+"/portfolio").json()[0]["total"]==2

    assert c.get(w+"/planning-members").json()[0]["subject"]=="alice"
    assert c.delete(base+"/milestones/"+mid).status_code==409
    assert c.put(base+"/tasks/"+t["id"]+"/plan",json={}).status_code==200
    assert c.delete(base+"/milestones/"+mid).status_code==204
    assert c.delete(w+"/templates/"+template.json()["id"]).status_code==204
    assert c.get(w+"/templates").json()==[]


def test_board_can_be_limited_to_one_project(client, monkeypatch):
    """PB-1408: the board loads only the project chosen in the header."""
    c, wid = client
    monkeypatch.setattr(planning_routes, "session_factory", core.session_factory)
    a = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "A", "key": "PA"}).json()
    b = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "B", "key": "PBB"}).json()
    ta = c.post(f"/api/v1/projects/{a['id']}/tasks", json={"title": "In A"}).json()
    c.post(f"/api/v1/projects/{b['id']}/tasks", json={"title": "In B"})
    url = f"/api/v1/workspaces/{wid}/planning"
    assert [x["id"] for x in c.get(url, params={"project": a["id"]}).json()["tasks"]] == [ta["id"]]
    assert len(c.get(url).json()["tasks"]) == 2


def test_quick_capture_lands_in_the_inbox_and_belongs_to_the_only_member(client, monkeypatch):
    """PB-1411: in a one-member workspace new work is theirs; quick capture (status inbox) shows up in the Inbox."""
    c, wid = client
    monkeypatch.setattr(planning_routes, "session_factory", core.session_factory)
    p = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Solo", "key": "SO"}).json()
    base = f"/api/v1/projects/{p['id']}/tasks"
    titles = [f"Idee {i}" for i in range(5)]
    for title in titles:
        assert c.post(base, json={"title": title, "status": "inbox"}).status_code == 201
    crit = c.post(base, json={"title": "Server ligt plat", "priority": "critical", "status": "inbox"}).json()
    explicit = c.post(base, json={"title": "Voor niemand", "assignee": None}).json()
    url = f"/api/v1/workspaces/{wid}/planning"
    inbox = c.get(url, params={"mode": "inbox"}).json()["tasks"]
    assert {x["title"] for x in inbox} == set(titles) | {"Server ligt plat"}
    assert all(x["assignee"] == "alice" for x in inbox)
    assert [x["id"] for x in c.get(url, params={"mode": "focus"}).json()["tasks"]] == [crit["id"]]
    mine = {x["id"] for x in c.get(url, params={"mode": "mine"}).json()["tasks"]}
    assert explicit["id"] not in mine  # an explicit "nobody" stays unassigned
    assert c.post(base, json={"title": "x", "status": "done"}).status_code == 422
