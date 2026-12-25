"""PB-1603: the same open dependency and progress on every surface."""
from test_dashboard import client  # noqa: F401
from projectboard import core, verification_routes
from projectboard.main import app
from projectboard.auth import identity


def test_reporting(client, monkeypatch):
    c, wid = client
    monkeypatch.setattr(verification_routes, "session_factory", core.session_factory)
    w = f"/api/v1/workspaces/{wid}"
    assert c.get(w + "/pulse").json()["counts"]["open"] == 0
    p = c.post(w + "/projects", json={"name":"Test","key":"RP"}).json()
    base = f"/api/v1/projects/{p['id']}"
    a, b = [c.post(base + "/tasks", json={"title": title, "status":"ready", "assignee":"alice"}).json()
            for title in ("First", "Waiting")]
    skipped = c.post(base + "/tasks", json={"title":"Not in scope"}).json()
    assert c.put(base + "/tasks/" + skipped["id"], json={**skipped, "status":"cancelled"}).is_success
    task = base + "/tasks/" + b["id"]
    assert c.put(task + "/relations", json={"prerequisites":[a["id"]]}).is_success
    mid = c.post(base + "/milestones", json={"name":"Launch","due_date":"2027-01-08"}).json()["id"]
    assert c.put(task + "/plan", json={"assignee":"alice","milestone_id":mid}).is_success
    assert c.get(base + "/roadmap").json()[0]["tasks"][0]["waiting_on"][0]["key"] == a["key"]
    dashboard = c.get(w + "/dashboard").json()
    assert c.get(w + "/pulse").json()["counts"] == dashboard["counts"]
    assert [row["id"] for row in dashboard["resume"]] == [a["id"]]
    portfolio = c.get(w + "/portfolio").json()[0]
    assert portfolio["total"] == dashboard["portfolio"][0]["total"] == 2
    assert portfolio["blocked"] == dashboard["counts"]["blocked"] == 1
    assert portfolio["milestone"]["name"] == "Launch"
    assert {k: v for k, v in portfolio["flow"].items() if v} == {"ready": 2, "cancelled": 1}
    summary = c.get(base + "/release-readiness").json()
    assert "tasks" not in summary
    assert summary["verified"] == summary["approved"] == summary["required"] == 0
    assert summary["blocked"] == 1
    assert c.post(task + "/criteria", json={"description":"QA"}).is_success
    details = c.get(base + "/release-readiness?details=true").json()
    assert details["required"] == 1 and details["approved"] == 0 and details["blocked"] == 1
    assert details["tasks"][1]["missing"] == 1
    assert details["tasks"][1]["dependency"]
    app.dependency_overrides[identity] = lambda:"outsider"
    for path in (w + "/pulse",w + "/portfolio",base + "/roadmap",base + "/release-readiness?details=true"):
        assert c.get(path).status_code in (403,404)
