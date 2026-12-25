"""PB-2003: the stdio bridge fetches and renews a client_credentials token for a long-running worker, and passes the
server's reason with a failed request."""
import pytest
from projectboard import mcp_server


class Response:
    def __init__(self, status, body):
        self.status_code, self.body = status, body
        self.is_success = 200 <= status < 300

    def json(self):
        return self.body


def fake_client(calls, token_responses, api_response=None):
    class Client:
        def __init__(self, **kwargs):
            calls.append(("client", kwargs.get("proxy")))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, data):
            calls.append(("token", url, data))
            return token_responses.pop(0)

        def request(self, method, url, json=None, headers=None):
            calls.append(("api", url, headers["Authorization"]))
            return api_response
    return Client


@pytest.fixture
def env(monkeypatch, tmp_path):
    for name in ("PROJECTBOARD_HTTPS_PROXY", "PROJECTBOARD_ACCESS_TOKEN", "PROJECTBOARD_CLIENT_SECRET", "PROJECTBOARD_TOKEN_USERNAME", "PROJECTBOARD_TOKEN_SCOPE"):
        monkeypatch.delenv(name, raising=False)
    password = tmp_path / "password"
    password.write_text("app-password\n")
    monkeypatch.setenv("PROJECTBOARD_API_URL", "https://board.test")
    monkeypatch.setenv("PROJECTBOARD_TOKEN_URL", "https://id.test/application/o/token/")
    monkeypatch.setenv("PROJECTBOARD_CLIENT_ID", "hermes-worker")
    monkeypatch.setenv("PROJECTBOARD_TOKEN_USERNAME", "hermes-svc")
    monkeypatch.setenv("PROJECTBOARD_TOKEN_PASSWORD_FILE", str(password))
    monkeypatch.setattr(mcp_server, "cached_token", {"value": "", "expires": 0.0})
    clock = [1000.0]
    monkeypatch.setattr(mcp_server.time, "monotonic", lambda: clock[0])
    return clock


def test_client_credentials_token_is_cached_and_renewed(env, monkeypatch):
    calls = []
    tokens = [Response(200, {"access_token": "first", "expires_in": 300}), Response(200, {"access_token": "second", "expires_in": 300})]
    monkeypatch.setattr(mcp_server.httpx, "Client", fake_client(calls, tokens, Response(200, {"ok": True})))
    assert mcp_server.request("GET", "/me") == {"ok": True}
    assert mcp_server.request("GET", "/me") == {"ok": True}
    env[0] += 250  # within a minute of expiry: renew
    mcp_server.request("GET", "/me")
    token_calls = [call for call in calls if call[0] == "token"]
    assert len(token_calls) == 2
    assert token_calls[0][2] == {"grant_type": "client_credentials", "client_id": "hermes-worker",
                                 "username": "hermes-svc", "password": "app-password"}
    assert [call[2] for call in calls if call[0] == "api"] == ["Bearer first", "Bearer first", "Bearer second"]


def test_fixed_token_wins_and_plain_http_token_url_is_refused(env, monkeypatch):
    calls = []
    monkeypatch.setattr(mcp_server.httpx, "Client", fake_client(calls, [], Response(200, {})))
    monkeypatch.setenv("PROJECTBOARD_ACCESS_TOKEN", "fixed")
    mcp_server.request("GET", "/me")
    assert calls == [("client", None), ("api", "https://board.test/api/v1/me", "Bearer fixed")]
    monkeypatch.delenv("PROJECTBOARD_ACCESS_TOKEN")
    monkeypatch.setenv("PROJECTBOARD_TOKEN_URL", "http://id.test/token")
    with pytest.raises(ValueError, match="HTTPS token endpoint"):
        mcp_server.access_token()


def test_failed_request_names_the_server_reason(env, monkeypatch):
    calls = []
    monkeypatch.setenv("PROJECTBOARD_ACCESS_TOKEN", "fixed")
    monkeypatch.setattr(mcp_server.httpx, "Client", fake_client(calls, [], Response(409, {"detail": "Task changed since claim"})))
    with pytest.raises(RuntimeError, match=r"\(409\)\. Task changed since claim\. Read the current task"):
        mcp_server.request("POST", "/projects/x/tasks/y/lease/heartbeat", {})


def test_https_proxy_carries_token_and_api_calls(env, monkeypatch):
    calls = []
    tokens = [Response(200, {"access_token": "first", "expires_in": 300})]
    monkeypatch.setattr(mcp_server.httpx, "Client", fake_client(calls, tokens, Response(200, {})))
    monkeypatch.setenv("PROJECTBOARD_HTTPS_PROXY", "http://192.0.2.3:8443")
    mcp_server.request("GET", "/me")
    assert [call[1] for call in calls if call[0] == "client"] == ["http://192.0.2.3:8443"] * 2
    for bad in ("https://proxy.test:8443", "http://user:pw@proxy.test:8443", "http://proxy.test"):
        monkeypatch.setenv("PROJECTBOARD_HTTPS_PROXY", bad)
        with pytest.raises(ValueError, match="must be http://host:port"):
            mcp_server.upstream_proxy()
