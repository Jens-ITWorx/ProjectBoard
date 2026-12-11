import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from projectboard.main import app
from projectboard.auth import identity
from projectboard.database import Base
from projectboard.models import Workspace, Membership
from projectboard import core, detail_routes, workspaces

@pytest.fixture
def client(monkeypatch):
    engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory=sessionmaker(bind=engine)
    for module in (core,detail_routes,workspaces):
        monkeypatch.setattr(module,"session_factory",lambda:factory)
    with factory() as db,db.begin():
        w=Workspace(name="Test")
        db.add(w);db.flush()
        wid=str(w.id)
        db.add(Membership(workspace_id=w.id,subject="alice",role="owner"))
    app.dependency_overrides[identity]=lambda:"alice"
    try:
        yield TestClient(app),wid
    finally:
        app.dependency_overrides.clear()
        engine.dispose()

def test_workspace_flow(client):
    c,wid=client
    p=c.post(f"/api/v1/workspaces/{wid}/projects",json={"name":"Test","key":"PB"})
    assert p.status_code==201
    base=f"/api/v1/projects/{p.json()['id']}/tasks"
    a=c.post(base,json={"title":"First"}).json()
    b=c.post(base,json={"title":"Second"}).json()
    assert a["key"]=="PB-0001" and b["key"]=="PB-0002"
    pa=base+"/"+a["id"]
    pb=base+"/"+b["id"]
    item=c.post(pa+"/checklist",json={"title":"Test"}).json()
    assert c.put(pa+"/checklist/"+item["id"],json={"title":"Test","done":True}).json()["done"]
    assert c.put(pa+"/relations",json={"prerequisites":[b["id"]],"blocker":"Waiting"}).status_code==200
    assert c.put(pb+"/relations",json={"prerequisites":[a["id"]]}).status_code==409
    assert c.get(pa+"/details").json()["blocker"]=="Waiting"
    assert c.put(pb+"/relations",json={"parent_id":a["id"]}).status_code==200
    assert c.put(pa+"/relations",json={"parent_id":b["id"]}).status_code==409
    app.dependency_overrides[identity]=lambda:"bob"
    assert c.get(base).status_code==403

def test_completion_gates(client):
    c,wid=client
    p=c.post(f"/api/v1/workspaces/{wid}/projects",json={"name":"Test","key":"PB"}).json()
    base=f"/api/v1/projects/{p['id']}/tasks"
    a=c.post(base,json={"title":"First"}).json()
    b=c.post(base,json={"title":"Second"}).json()
    pa=base+"/"+a["id"]
    pb=base+"/"+b["id"]
    done={"title":"First","status":"done"}
    i=c.post(pa+"/checklist",json={"title":"Check"}).json()
    assert c.put(pa,json=done).status_code==409
    assert c.put(pa+"/checklist/"+i["id"],json={"title":"Check","done":True}).status_code==200
    assert c.put(pa+"/relations",json={"prerequisites":[b["id"]],"blocker":"Waiting"}).status_code==200
    assert c.put(pa,json=done).status_code==409
    assert c.put(pa+"/relations",json={"prerequisites":[b["id"]]}).status_code==200
    assert c.put(pa,json=done).status_code==409
    assert c.put(pb,json={"title":"Second","status":"done"}).status_code==200
    assert c.put(pa,json=done).status_code==200
