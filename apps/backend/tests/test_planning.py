from test_core_api import client
from projectboard import core,planning_routes

def test_planning_workflow(client,monkeypatch):
    c,wid=client
    monkeypatch.setattr(planning_routes,"session_factory",core.session_factory)
    w=f"/api/v1/workspaces/{wid}"
    p=c.post(w+"/projects",json={"name":"Planning","key":"PL"}).json()
    base=f"/api/v1/projects/{p['id']}"
    t=c.post(base+"/tasks",json={"title":"Priority task","priority":"high"}).json()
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
