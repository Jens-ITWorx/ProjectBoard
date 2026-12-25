import pytest
from starlette.testclient import TestClient
from projectboard.mcp_http import app

@pytest.fixture(scope="module")
def mcp_client():
    with TestClient(app,base_url="http://127.0.0.1:8000") as c:
        yield c

def test_missing_token(mcp_client):
    assert mcp_client.post("/mcp",json={}).status_code==401

def test_missing_api_base_fails_closed(mcp_client, monkeypatch):
    monkeypatch.delenv("PROJECTBOARD_API_URL", raising=False)
    response = mcp_client.post("/mcp", headers={"Authorization": "Bearer test"}, json={})
    assert response.status_code == 503

def test_origin_denied(mcp_client,monkeypatch):
    monkeypatch.delenv("MCP_ALLOWED_ORIGINS",raising=False)
    assert mcp_client.post("/mcp",headers={"Origin":"https://untrusted.example","Authorization":"Bearer test"},json={}).status_code==403


def test_optional_oauth_discovery(mcp_client, monkeypatch):
    monkeypatch.setenv("MCP_RESOURCE_URL", "https://projectboard.example/mcp")
    monkeypatch.setenv("MCP_AUTHORIZATION_SERVER", "https://identity.example/application/o/projectboard/")
    discovery = "/.well-known/oauth-protected-resource/mcp"
    response = mcp_client.post("/mcp", json={}, headers={"X-Forwarded-Host":"untrusted.example"})
    assert response.status_code==401
    assert response.headers["WWW-Authenticate"]==f'Bearer resource_metadata="https://projectboard.example{discovery}"'
    expected={
        "resource":"https://projectboard.example/mcp",
        "authorization_servers":["https://identity.example/application/o/projectboard/"],
        "bearer_methods_supported":["header"],
        "resource_name":"ProjectBoard",
        "scopes_supported":["openid","profile","offline_access"],
    }
    assert mcp_client.get(discovery).json()==expected
    assert mcp_client.get("/.well-known/oauth-protected-resource").json()==expected
    monkeypatch.setenv("MCP_SCOPES", "openid")
    assert mcp_client.get(discovery).json()["scopes_supported"]==["openid"]
    monkeypatch.setenv("MCP_RESOURCE_URL", "https://projectboard.example/unexpected")
    assert mcp_client.post("/mcp", json={}).status_code==503

def test_protocol_tools(mcp_client,monkeypatch):
    from projectboard import mcp_http
    class FakeClient:
        def __init__(self,**kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self,*args): pass
        async def get(self,*args,**kwargs):
            from httpx import Response
            return Response(200)
    monkeypatch.setenv("PROJECTBOARD_API_URL","https://projectboard.example")
    monkeypatch.setattr(mcp_http.httpx,"AsyncClient",FakeClient)
    headers={"Authorization":"Bearer test","Accept":"application/json, text/event-stream","MCP-Protocol-Version":"2025-03-26"}
    response=mcp_client.post("/mcp",headers=headers,json={"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"test","version":"1"}}})
    assert response.status_code==200
    response=mcp_client.post("/mcp",headers=headers,json={"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}})
    assert response.status_code==200
    tools = {t["name"]:t for t in response.json()["result"]["tools"]}
    assert {"claim_task","project_changes","handoff","list_workspaces","list_projects",
            "list_ready_tasks","task_work_pack","set_task_status","set_checklist_done",
            "whoami","search","fetch","create_task","add_checklist_item","add_comment","list_comments","issue_sync_status",
            "next_tasks","block_task"} <= tools.keys()
    for name,tool in tools.items():
        assert tool["description"], name
        assert tool["annotations"]["openWorldHint"] is (name in {"read_code", "request_execution", "create_task", "add_comment"}), name
        assert tool["annotations"]["destructiveHint"] is False, name
    for name in ("search","fetch","whoami","list_comments","issue_sync_status"):
        assert tools[name]["annotations"]["readOnlyHint"] is True
    for name in ("create_task","add_checklist_item","add_comment"):
        assert tools[name]["annotations"]["readOnlyHint"] is False
    assert tools["list_ready_tasks"]["annotations"]["readOnlyHint"] is True
    assert tools["set_task_status"]["annotations"]["readOnlyHint"] is False

    from projectboard import mcp_server
    from uuid import uuid4
    pid=str(uuid4())
    seen=[]
    def upstream(method,path,body=None):
        seen.append((method,path,mcp_server.request_token.get()))
        return {"project":{"id":pid},"tasks":[]}
    monkeypatch.setattr(mcp_server,"request",upstream)
    response=mcp_client.post("/mcp",headers=headers,json={"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"project_context","arguments":{"project_id":pid}}})
    assert response.status_code==200
    assert not response.json()["result"].get("isError",False)
    assert seen==[("GET",f"/projects/{pid}/agent-context?offset=0&limit=25&brief=true","test")]


def test_search_and_fetch_tools(monkeypatch):
    from uuid import uuid4
    from projectboard import mcp_server
    pid,tid=uuid4(),uuid4()
    monkeypatch.setenv("PROJECTBOARD_WEB_URL","https://projectboard.example")
    monkeypatch.delenv("PROJECTBOARD_TASK_URL",raising=False)
    calls=[]
    def upstream(method,path,body=None,lease_token=None):
        calls.append((method,path,body,lease_token))
        if path.startswith("/search"):
            return {"results":[{"type":"task","id":str(tid),"project_id":str(pid),"key":"PB-0001","title":"Fix","status":"ready"}]}
        return {"task":{"key":"PB-0001","title":"Fix","status":"ready","priority":"normal","description":"Body"},
                "checklist":[{"id":"i1","title":"Test","done":True}],"criteria":[],"blocker":None,
                "issue":{"repository":"owner/repo","number":7,"state":"linked"}}
    monkeypatch.setattr(mcp_server,"request",upstream)
    found=mcp_server.search("PB-0001 & x")
    assert calls[0][1]=="/search?q=PB-0001+%26+x&limit=20"
    assert found["results"][0]["id"]==f"task:{pid}:{tid}"
    assert found["results"][0]["url"]=="https://projectboard.example/"
    monkeypatch.setenv("PROJECTBOARD_TASK_URL","https://projectboard.example/projects/{project_id}/tasks/{task_id}")
    assert mcp_server.search("x")["results"][0]["url"]==f"https://projectboard.example/projects/{pid}/tasks/{tid}"
    page=mcp_server.fetch(found["results"][0]["id"])
    assert calls[-1][1]==f"/projects/{pid}/tasks/{tid}/agent-work-pack"
    assert "- [x] Test" in page["text"] and "owner/repo#7" in page["text"]
    import pytest
    with pytest.raises(ValueError):
        mcp_server.fetch("task:../../admin")
    lease=uuid4()
    mcp_server.add_comment(pid,tid,lease,"Done")
    assert calls[-1]==("POST",f"/projects/{pid}/tasks/{tid}/comments",{"body":"Done"},lease)
    mcp_server.create_task(pid,"New")
    assert calls[-1]==("POST",f"/projects/{pid}/tasks/inbox",{"title":"New","description":"","priority":"normal"},None)
