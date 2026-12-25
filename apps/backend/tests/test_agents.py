from test_core_api import client
from projectboard import agent_routes,core
from projectboard.auth import identity
from projectboard.main import app

def test_lease_flow(client,monkeypatch):
    c,wid=client
    monkeypatch.setattr(agent_routes,"session_factory",core.session_factory)
    p=c.post(f"/api/v1/workspaces/{wid}/projects",json={"name":"Test","key":"PB"}).json()
    base=f"/api/v1/projects/{p['id']}"
    t=c.post(base+"/tasks",json={"title":"Task"}).json()
    task=base+"/tasks/"+t["id"]
    # PB-2101: an owner is a person and cannot be turned into an agent.
    assert c.put(f"/api/v1/workspaces/{wid}/agents",json={"subject":"alice","permission":"claim"}).status_code==409
    assert c.put(f"/api/v1/workspaces/{wid}/agents",json={"subject":"worker","permission":"claim","project_ids":[p["id"]]}).status_code==200
    app.dependency_overrides[identity]=lambda:"worker"
    assert c.put(task,json={"title":"Changed","status":"backlog"}).status_code==409
    lease=c.post(task+"/lease/claim",json={})
    assert lease.status_code==200
    token=lease.json()["token"]
    assert c.post(task+"/lease/claim",json={}).status_code==409
    assert c.put(task,json={"title":"Changed","status":"backlog"},headers={"X-Task-Lease":token}).status_code==200
    assert c.post(task+"/lease/heartbeat",json={"token":token}).status_code==200
    assert c.post(task+"/lease/handoff",json={"token":token,"note":"Next step"}).status_code==200
    delta=c.get(base+"/agent-context/delta").json()
    assert len(delta["events"])==3
    assert c.get(base+"/agent-context/delta",params={"cursor":delta["cursor"]}).json()["events"]==[]
    assert c.post(task+"/lease/heartbeat",json={"token":token}).status_code==409

    assert c.post(base+"/tasks",json={"title":"Forbidden"}).status_code==403
    assert c.put(f"/api/v1/workspaces/{wid}/agents",json={"subject":"alice","permission":"claim"}).status_code==403


def test_scoped_agent_discovery_and_workflow(client, monkeypatch):
    from uuid import uuid4

    from projectboard import planning_routes, repository_routes

    c, wid = client
    for module in (agent_routes, planning_routes, repository_routes):
        monkeypatch.setattr(module, "session_factory", core.session_factory)
    workspace = f"/api/v1/workspaces/{wid}"
    allowed = c.post(workspace+"/projects",json={"name":"Allowed","key":"OK"}).json()
    hidden = c.post(workspace+"/projects",json={"name":"Hidden","key":"NO"}).json()
    base = f"/api/v1/projects/{allowed['id']}"
    candidate = c.post(base+"/tasks",json={"title":"Candidate","description":"Task context"}).json()
    blocked = c.post(base+"/tasks",json={"title":"Blocked"}).json()
    assert c.post(f"/api/v1/projects/{hidden['id']}/tasks",json={"title":"Private task"}).status_code==201
    task = base+"/tasks/"+candidate["id"]
    item = c.post(task+"/checklist",json={"title":"Run tests"}).json()
    assert c.put(base+"/tasks/"+blocked["id"]+"/relations",json={"prerequisites":[candidate["id"]]}).status_code==200
    register = {"subject":"scoped-agent","permission":"claim"}
    assert c.put(workspace+"/agents",json={**register,"project_ids":[str(uuid4())]}).status_code==422
    assert c.put(workspace+"/agents",json={**register,"permission":"read","project_ids":[allowed["id"]]}).status_code==200
    app.dependency_overrides[identity] = lambda:"scoped-agent"
    assert c.get("/api/v1/workspaces").json()[0]["role"]=="viewer"
    assert c.post(task+"/lease/claim",json={}).status_code==403
    app.dependency_overrides[identity] = lambda:"alice"
    assert c.put(workspace+"/agents",json={**register,"project_ids":[allowed["id"]]}).status_code==200
    app.dependency_overrides[identity] = lambda:"scoped-agent"
    assert [row["id"] for row in c.get(workspace+"/projects").json()]==[allowed["id"]]
    assert c.get(f"/api/v1/projects/{hidden['id']}/tasks").status_code==403
    assert {row["project_id"] for row in c.get(workspace+"/planning").json()["tasks"]}=={allowed["id"]}
    assert [row["id"] for row in c.get(workspace+"/portfolio").json()]==[allowed["id"]]
    assert c.get(workspace+"/repositories").status_code==403
    context = c.get(base+"/agent-context",params={"limit":1,"brief":True}).json()
    assert context["next_offset"]==1 and "description" not in context["tasks"][0]
    ready = c.get(base+"/agent-ready-tasks").json()
    assert [row["id"] for row in ready["tasks"]]==[candidate["id"]]
    assert c.post(base+"/tasks/"+blocked["id"]+"/lease/claim",json={}).status_code==409
    pack = c.get(task+"/agent-work-pack").json()
    assert pack["task"]["description"]=="Task context" and pack["checklist"]==[item]
    lease = c.post(task+"/lease/claim",json={}).json()["token"]
    assert c.get(base+"/agent-ready-tasks").json()["tasks"]==[]
    assert c.patch(task+"/agent-status",json={"status":"in_progress"},headers={"X-Task-Lease":str(uuid4())}).status_code==409
    headers = {"X-Task-Lease":lease}
    assert c.patch(task+"/agent-status",json={"status":"done"},headers=headers).status_code==422
    assert c.patch(task+"/agent-status",json={"status":"in_progress"},headers=headers).json()["status"]=="in_progress"
    assert c.patch(task+"/checklist/"+item["id"],json={"done":True},headers=headers).json()=={**item,"done":True}
    assert c.post(task+"/lease/handoff",json={"token":lease,"note":"Tests run"}).json()["released"]
    app.dependency_overrides[identity] = lambda:"alice"
    assert c.put(workspace+"/agents",json={**register,"permission":"disabled"}).status_code==200
    app.dependency_overrides[identity] = lambda:"scoped-agent"
    assert c.get("/api/v1/workspaces").json()==[]
    assert c.get(base+"/tasks").status_code==403
