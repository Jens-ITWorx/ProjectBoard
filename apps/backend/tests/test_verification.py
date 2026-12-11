from test_core_api import client
from projectboard import verification_routes,core
from projectboard.main import app
from projectboard.auth import identity
from projectboard.models import Membership
from uuid import UUID

def test_verification_gate(client,monkeypatch):
    c,wid=client
    monkeypatch.setattr(verification_routes,"session_factory",core.session_factory)
    p=c.post(f"/api/v1/workspaces/{wid}/projects",json={"name":"Test","key":"PB"}).json()
    base=f"/api/v1/projects/{p['id']}"
    t=c.post(base+"/tasks",json={"title":"Task"}).json()
    task=base+"/tasks/"+t["id"]
    criterion=c.post(task+"/criteria",json={"description":"Tests pass"}).json()["id"]
    assert c.put(task,json={"title":"Task","status":"done"}).status_code==409
    evidence=c.post(task+"/criteria/"+criterion+"/evidence",json={"kind":"ci","reference":"run 123"}).json()["id"]
    review=task+"/evidence/"+evidence+"/reviews"
    assert c.post(review,json={"decision":"approved","note":"Checked"}).status_code==403
    with core.session_factory()() as db,db.begin():
        db.add(Membership(workspace_id=UUID(str(wid)),subject="reviewer",role="admin"))
    app.dependency_overrides[identity]=lambda:"reviewer"
    try:
        assert c.post(review,json={"decision":"rejected","note":"Insufficient"}).status_code==201
        assert c.put(task,json={"title":"Task","status":"done"}).status_code==409
        assert c.post(review,json={"decision":"approved","note":"Verified"}).status_code==201
        assert c.get(task+"/verification").json()["passed"]
        assert c.put(task,json={"title":"Task","status":"done"}).status_code==200
        assert c.get(base+"/verification-report").json()["tasks"][0]["passed"]
        assert c.post(review,json={"decision":"rejected","note":"Closed"}).status_code==409
        assert c.get(base+"/release-readiness").json()["ready"]
        assert c.post(task+"/evidence/"+evidence+"/revoke",json={"decision":"rejected","note":"Regression"}).json()["task_status"]=="verification"
        assert not c.get(base+"/release-readiness").json()["ready"]
        revised=c.post(task+"/criteria/"+criterion+"/revision",json={"description":"New requirement"})
        assert revised.status_code==201
        assert not c.get(task+"/verification").json()["passed"]
    finally:
        app.dependency_overrides[identity]=lambda:"alice"
