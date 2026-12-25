"""PB-1410: the menu learns which optional areas a project uses."""
from uuid import UUID

from test_core_api import client  # noqa: F401  (fixture)
from projectboard import core, ux_routes
from projectboard.integration_models import Integration


def test_features_count_what_the_project_uses(client, monkeypatch):  # noqa: F811
    c, wid = client
    monkeypatch.setattr(ux_routes, "session_factory", core.session_factory)
    p = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Nav", "key": "NV"}).json()
    url = f"/api/v1/projects/{p['id']}/features"
    assert c.get(url).json() == {"repositories": 0, "agents": 0, "integrations": 0}
    with core.session_factory()() as db, db.begin():
        db.add(Integration(project_id=UUID(p["id"]), source="repopulse", enabled=True))
    assert c.get(url).json()["integrations"] == 1
