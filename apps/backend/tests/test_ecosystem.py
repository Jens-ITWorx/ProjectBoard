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


def test_health_follows_recorded_runs_instead_of_the_settings_of_the_api(client,monkeypatch):
    from datetime import timedelta
    c,wid=client
    monkeypatch.setattr(integration_routes,"session_factory",core.session_factory)
    p=c.post(f"/api/v1/workspaces/{wid}/projects",json={"name":"Runs","key":"RU"}).json()
    base=f"/api/v1/projects/{p['id']}"
    iid=UUID(c.put(base+"/integrations/projectbrain",json={"enabled":True}).json()["id"])
    now=datetime.now(timezone.utc)

    def health(age,state="success"):
        at=now-age
        with core.session_factory()() as db, db.begin():
            db.query(SyncRun).delete()
            db.add(SyncRun(integration_id=iid,started_at=at,finished_at=at,state=state,accepted=0))
        row=c.get(base+"/integration-health").json()[0]
        return row["state"],row["native_configured"],row["overdue"]

    # Only the worker has the provider settings here; the API reads what the worker recorded.
    assert health(timedelta(minutes=5))==("observed",True,False)
    assert health(timedelta(minutes=5),"failed")==("attention",True,False)
    assert health(timedelta(hours=2))==("attention",True,True)
    monkeypatch.setenv("PROJECTBOARD_INTEGRATION_STALE_AFTER","10800")
    assert health(timedelta(hours=2))==("observed",True,False)
    monkeypatch.delenv("PROJECTBOARD_INTEGRATION_STALE_AFTER")
    c.put(base+"/integrations/projectbrain",json={"enabled":False})
    assert health(timedelta(hours=2))==("disabled",True,False)
