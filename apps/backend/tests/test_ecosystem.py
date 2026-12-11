from test_core_api import client
from projectboard import core,integration_routes
from projectboard.integration_models import SyncRun
from datetime import datetime, timezone
from uuid import UUID

def test_configuration_and_history(client,monkeypatch):
    c,wid=client
    monkeypatch.setattr(integration_routes,"session_factory",core.session_factory)
    p=c.post(f"/api/v1/workspaces/{wid}/projects",json={"name":"Ecosystem","key":"EC"}).json()
    base=f"/api/v1/projects/{p['id']}"
    r=c.put(base+"/integrations/repopulse",json={"enabled":True})
    assert r.status_code==200
    iid=r.json()["id"]
    assert c.get(base+"/integrations").json()[0]["id"]==iid
    assert c.get(base+"/integration-health").json()[0]["counts"]=={}
    assert c.get(base+"/integration-health").json()[0]["state"]=="needs_configuration"
    assert c.get(base+"/integration-events").json()["events"]==[]
    assert c.post(f"/api/v1/integrations/{iid}/events",json={}).status_code==503
    integration_id = UUID(iid)
    prefix = f"PROJECTBOARD_INTEGRATION_{integration_id.hex.upper()}_"
    monkeypatch.setenv(prefix+"URL","https://source.example")
    monkeypatch.setenv(prefix+"TARGET","fixture")
    assert c.get(base+"/integration-health").json()[0]["state"]=="waiting"
    now = datetime.now(timezone.utc)
    with core.session_factory()() as db, db.begin():
        db.add(SyncRun(integration_id=integration_id,started_at=now,finished_at=now,state="success",accepted=0))
    result = c.get(base+"/integration-health").json()[0]
    assert result["state"]=="observed" and result["native_configured"] and result["last_sync"]["accepted"]==0
    assert "source.example" not in str(result)
