"""PB-2102: the MCP bridge lists the tools an identity can use, keeps serving during a slow call, and helps with a wrong path."""
import asyncio
import inspect
import threading
from uuid import uuid4

import httpx
import pytest
from starlette.testclient import TestClient
from test_core_api import client  # noqa: F401
from test_hermes_execution_api import as_hermes, fixture
from projectboard import mcp_http, mcp_server
from projectboard.execution_contract import typed_handoff_required
from projectboard.main import app

VALUES = {"query": "x", "id": f"task:{uuid4()}:{uuid4()}", "status": "in_progress", "done": True, "kind": "test", "reference": "x",
          "note": "x", "question": "x", "body": "x", "title": "x", "mode": "implementation", "repository": "team/app",
          "instance": "https://git.test", "base_sha": "a" * 40, "outcome": "analysis"}


def names(subject=None):
    return {tool.name for tool in mcp_server.mcp._tool_manager.list_tools() if mcp_server.offered(tool.name, subject)}


def test_hermes_sees_exactly_what_the_api_lets_it_call(client, monkeypatch):
    c, ws, (pid,), tid, path, criterion, token = fixture(client, monkeypatch)
    as_hermes(monkeypatch)
    refused, current = set(), None
    api = TestClient(app, raise_server_exceptions=False, headers=c.headers)  # only who may call matters here, not what the call finds

    def request(method, path, body=None, lease_token=None):
        response = api.request(method, "/api/v1" + path, json=body, headers={"X-Task-Lease": str(lease_token)} if lease_token else {})
        if response.status_code == 403 and response.json()["detail"] == "Restricted worker identity":
            refused.add(current)
        raise RuntimeError("enough")
    monkeypatch.setattr(mcp_server, "request", request)
    for current in names():
        function = getattr(mcp_server, current)
        arguments = {name: VALUES.get(name) or uuid4() for name, parameter in inspect.signature(function).parameters.items()
                     if parameter.default is parameter.empty}
        with pytest.raises(RuntimeError, match="enough"):
            function(**arguments)
    # handoff and fetch are possible but not useful to Hermes.
    assert names() - refused == mcp_server.HERMES_TOOLS | {"handoff", "fetch"}
    assert names("hermes:x") == mcp_server.HERMES_TOOLS
    assert names("executor:x") == {"whoami", "list_workspaces"}
    assert names("alice") == names("chatgpt:x") == names() - mcp_server.HERMES_ONLY


@pytest.mark.parametrize("value,text", [("false", True), (" OFF ", True), ("true", False), ("", False), (None, False)])
def test_without_an_executor_hermes_delivers_as_text(monkeypatch, value, text):
    if value is None:
        monkeypatch.delenv("HERMES_TYPED_HANDOFF_REQUIRED", raising=False)
    else:
        monkeypatch.setenv("HERMES_TYPED_HANDOFF_REQUIRED", value)
    assert typed_handoff_required() is not text  # the bridge and the API read the switch the same way
    execution = {"request_execution", "execution_status", "finish_task"}
    assert names("hermes:x") & (execution | {"handoff"}) == ({"handoff"} if text else execution)
    assert names("hermes:x") - {"handoff"} == mcp_server.HERMES_TOOLS - (execution if text else set())
    assert names("alice") == names() - mcp_server.HERMES_ONLY  # nobody else notices


@pytest.mark.parametrize("answer,expected", [({"subject": "hermes:x"}, "hermes:x"), ({"subject": "alice"}, "alice"), (None, None)])
def test_http_callers_get_their_own_list(monkeypatch, answer, expected):
    class Api:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def get(self, *args, **kwargs): return httpx.Response(200, json=answer)
    monkeypatch.setenv("PROJECTBOARD_API_URL", "https://projectboard.example")
    monkeypatch.setattr(mcp_http.httpx, "AsyncClient", Api)
    # The app's session manager runs once per process, so ask the middleware directly.
    seen = []

    async def inner(scope, receive, send):
        seen.append({tool.name for tool in await mcp_server.mcp.list_tools()})
    scope = {"type": "http", "method": "POST", "path": "/mcp", "query_string": b"", "headers": [(b"authorization", b"Bearer test")]}
    asyncio.run(mcp_http.AuthenticatedMCP(inner)(scope, None, None))
    assert seen == [names(expected)]
    assert mcp_server.request_subject.get() is None and mcp_server.request_token.get() is None


def test_a_local_bridge_asks_once_who_it_is(monkeypatch):
    calls = []

    def request(method, path):
        calls.append(path)
        if len(calls) == 1:
            raise httpx.ConnectError("not yet")
        return {"subject": "hermes:x"}
    monkeypatch.setattr(mcp_server, "request", request)
    monkeypatch.setattr(mcp_server, "own_subject", {"value": None})
    listed = [{tool.name for tool in asyncio.run(mcp_server.mcp.list_tools())} for _ in range(3)]
    assert listed == [names(), mcp_server.HERMES_TOOLS, mcp_server.HERMES_TOOLS]  # unknown shows everything, and is asked again
    assert calls == ["/me", "/me"]


def test_a_slow_call_does_not_block_the_bridge(monkeypatch):
    waiting, answer = threading.Event(), threading.Event()

    def request(method, path):
        waiting.set()
        assert answer.wait(20), "the event loop was blocked"
        return {"subject": "x"}
    monkeypatch.setattr(mcp_server, "request", request)

    async def both():
        slow = asyncio.create_task(mcp_server.mcp.call_tool("whoami", {}))
        while not waiting.is_set():
            await asyncio.sleep(0.01)
        answer.set()  # only reachable while the loop still runs
        return await slow
    assert "x" in str(asyncio.run(both()))


def test_registered_tools_keep_their_signature_and_stay_callable():
    tools = {tool.name: tool for tool in mcp_server.mcp._tool_manager.list_tools()}
    assert set(tools["read_code"].parameters["required"]) == {"project_id", "task_id", "lease_token"}
    assert tools["claim_task"].parameters["properties"]["seconds"]["default"] == 300
    assert not inspect.iscoroutinefunction(mcp_server.read_code)


def test_reading_code_leaves_room_for_the_directory_listing(monkeypatch):
    listing = "Path not found at this ref. src contains: " + "x" * 1450

    class Client:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def request(self, *args, **kwargs): return httpx.Response(404, json={"detail": listing})
    monkeypatch.setenv("PROJECTBOARD_API_URL", "https://board.test")
    monkeypatch.setenv("PROJECTBOARD_ACCESS_TOKEN", "fixture")
    monkeypatch.setattr(mcp_server, "client", Client)
    with pytest.raises(mcp_server.RequestFailed) as wrong_path:
        mcp_server.read_code(uuid4(), uuid4(), uuid4(), path="src/pages/home.py", ref="main")
    assert listing in str(wrong_path.value) and wrong_path.value.status == 404
    with pytest.raises(mcp_server.RequestFailed) as other:
        mcp_server.task_work_pack(uuid4(), uuid4())
    assert listing[:200] in str(other.value) and listing[:201] not in str(other.value)
