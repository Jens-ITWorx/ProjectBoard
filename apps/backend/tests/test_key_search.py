"""PB-1406: a visible task key finds that task first."""
from test_core_api import client  # noqa: F401  (fixture)
from projectboard import core, ux_routes


def test_search_finds_tasks_by_key(client, monkeypatch):  # noqa: F811
    c, wid = client
    monkeypatch.setattr(ux_routes, "session_factory", core.session_factory)
    web = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Website", "key": "WEB"}).json()
    app = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "App", "key": "APP"}).json()
    ids = [c.post(f"/api/v1/projects/{web['id']}/tasks", json={"title": f"Taak {i}"}).json()["id"] for i in range(1, 4)]
    other = c.post(f"/api/v1/projects/{app['id']}/tasks", json={"title": "Andere 3"}).json()["id"]
    url = f"/api/v1/workspaces/{wid}/search"

    for q in ("WEB-0003", "web-3", "web3", "WEB-03"):
        first = c.get(url, params={"q": q}).json()[0]
        assert first["id"] == ids[2] and first["exact"] is True and first["title"] == "WEB-0003 · Taak 3", q
    # A bare number needs the current project; without it nothing is guessed.
    assert c.get(url, params={"q": "3", "project": web["id"]}).json()[0]["id"] == ids[2]
    assert c.get(url, params={"q": "0001", "project": app["id"]}).json()[0]["id"] == other
    assert c.get(url, params={"q": "3"}).json() == []
    # The exact task is not listed twice; title matches still follow.
    results = c.get(url, params={"q": "web-1"}).json()
    assert [r["id"] for r in results if r["kind"] == "task"].count(ids[0]) == 1
    assert not any(r.get("exact") for r in c.get(url, params={"q": "WEB-0009"}).json())  # no such task
