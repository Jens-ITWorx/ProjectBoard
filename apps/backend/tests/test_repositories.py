from fastapi.testclient import TestClient
from projectboard.main import app
from projectboard import repository_routes
from projectboard.auth import identity
from projectboard.git_provider import GiteaProvider
from test_core_api import client

def test_import_and_link(client,monkeypatch):
    c,wid=client
    from projectboard import core
    monkeypatch.setattr(repository_routes,"session_factory",core.session_factory)
    monkeypatch.setenv("GITEA_OPERATOR_SUBJECTS","alice")
    monkeypatch.setenv("GITEA_BASE_URL","https://git.example.test")
    monkeypatch.setenv("GITEA_TOKEN","test")
    monkeypatch.setattr(GiteaProvider,"repositories",lambda self,page=1:[{"external_id":"1","full_name":"owner/repo","default_branch":"main","private":True}])
    base=f"/api/v1/workspaces/{wid}/repositories"
    assert c.post(base+"/sync").status_code==200
    assert c.post(base+"/sync").status_code==200
    rows=c.get(base).json()
    assert len(rows)==1
    p=c.post(f"/api/v1/workspaces/{wid}/projects",json={"name":"Test","key":"PB"}).json()
    link=f"/api/v1/projects/{p['id']}/repositories"
    assert c.put(link+"/"+rows[0]["id"]).status_code==200
    assert c.put(link+"/"+rows[0]["id"]).status_code==200
    assert len(c.get(link).json())==1
    assert c.delete(link+"/"+rows[0]["id"]).status_code==204
    assert c.get(link).json()==[]
    monkeypatch.delenv("GITEA_OPERATOR_SUBJECTS")
    assert c.post(base+"/sync").status_code==403

def test_webhook_rejects_bad_signature(monkeypatch):
    monkeypatch.setenv("GITEA_WEBHOOK_SECRET","test")
    assert TestClient(app).post("/api/v1/webhooks/gitea",json={}).status_code==401
