"""PB-1414: a project needs only a name; the key is suggested from it and stays unique."""
from projectboard.core import suggest_key
from test_core_api import client  # noqa: F401


def test_suggest_key_rules():
    assert suggest_key("Website vernieuwen", set()) == "WV"
    assert suggest_key("Website", set()) == "WEB"
    assert suggest_key("Één app voor België", set()) == "EAVB"
    assert suggest_key("3D printer", set()) == "DP"
    assert suggest_key("Website", {"WEB", "WEB2"}) == "WEB3"
    assert suggest_key("!!", set()) == "PRJ"
    assert suggest_key("X", set()) == "XPR"


def test_create_project_with_only_a_name(client):  # noqa: F811
    c, wid = client
    url = f"/api/v1/workspaces/{wid}/projects"
    first = c.post(url, json={"name": "Website vernieuwen"})
    assert first.status_code == 201 and first.json()["key"] == "WV"
    assert c.post(url, json={"name": "Wekelijkse verslagen"}).json()["key"] == "WV2"
    taken = c.post(url, json={"name": "Ander", "key": "WV"})
    assert taken.status_code == 409 and "WV" in taken.json()["detail"]
    assert c.post(url, json={"name": "Fout", "key": "wv"}).status_code == 422
