"""PB-0305 / PB-0703. Exercise provider boundaries without live credentials."""
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException

from projectboard.git_metadata import fetch_metadata
from projectboard.native_adapters import fetch
from projectboard.repository_routes import provider_access


def intercept(monkeypatch, handler):
    client = httpx.Client
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: client(transport=transport, **kwargs))


def test_github_discovery_and_expiry(monkeypatch):
    monkeypatch.setenv("GITEA_OPERATOR_SUBJECTS", "operator")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    for user, status in (("other", 403), ("operator", 503)):
        with pytest.raises(HTTPException) as error:
            provider_access(user, "github")
        assert error.value.status_code == status
    monkeypatch.setenv("GITHUB_TOKEN", "fixture")
    provider = provider_access("operator", "github")
    repo = dict(name="demo", full_name="team/demo", private=True, default_branch="main")
    seen = []

    def respond(request):
        assert request.headers["Authorization"] == "Bearer fixture"
        assert request.url.host == "api.github.com"
        seen.append(request.url.path)
        if request.url.path == "/user/repos":
            assert dict(request.url.params) == {"page": "2", "per_page": "30"}
            return httpx.Response(200, json=[dict(repo, id=9007199254740993)])
        assert request.url.params["state"] == "all"
        return httpx.Response(401)

    intercept(monkeypatch, respond)
    assert provider.repositories(2, 30) == [dict(repo, external_id="9007199254740993")]
    with pytest.raises(httpx.HTTPStatusError) as expired:
        fetch_metadata(provider, "team/demo", "pulls")
    assert expired.value.response.status_code == 401
    assert seen == ["/user/repos", "/repos/team/demo/pulls"]


def test_servicemap_scopes_events_and_rejects_redirects(monkeypatch):
    integration = uuid4()
    prefix = "PROJECTBOARD_INTEGRATION_" + integration.hex.upper() + "_"
    monkeypatch.setenv(prefix + "URL", "https://services.example")
    monkeypatch.setenv(prefix + "TARGET", "board&other")
    responses = iter([
        httpx.Response(200, json=[{"id": 18, "event_type": "Recovery", "message": "Ready"}]),
        httpx.Response(302, headers={"Location": "https://elsewhere.example"}),
    ])

    def respond(request):
        assert request.url.host == "services.example"
        assert request.url.path == "/api/v1/events"
        assert dict(request.url.params) == {"limit": "100", "service_id": "board&other"}
        return next(responses)

    intercept(monkeypatch, respond)
    event, = fetch("servicemap", integration)
    assert (event.kind, event.title, event.reference) == ("incident", "Recovery", "18")
    with pytest.raises(httpx.HTTPStatusError) as redirect:
        fetch("servicemap", integration)
    assert redirect.value.response.status_code == 302
