"""Regression tests for lease-fenced Hermes handoff recovery and immutable code review refs."""
import base64

from test_core_api import client  # noqa: F401
from test_hermes_flow import setup, grant, hermes, human, expire
from test_code_read import link, Response
from projectboard import code_routes, core

DOT = "a" * 40
MAIN = "b" * 40
MISSING = "c" * 40
MISMATCH = "d" * 40


def test_full_handoff_pages_require_the_current_task_lease(client, monkeypatch):
    c, ws, (pid, hidden) = setup(client, monkeypatch, ("FLOW", "OTHER"))
    grant(c, ws, [pid])
    base = "/api/v1/projects/" + pid
    tid = c.post(base + "/tasks", json={"title": "Review", "status": "ready"}).json()["id"]
    other = c.post(base + "/tasks", json={"title": "Other", "status": "ready"}).json()["id"]
    hidden_id = c.post("/api/v1/projects/" + hidden + "/tasks", json={"title": "Hidden", "status": "ready"}).json()["id"]
    path = base + "/tasks/" + tid
    human()
    for i in range(26):
        assert c.post(path + "/comments", json={"body": f"Earlier instruction {i}"}).status_code == 201
    hermes()
    token = c.post(path + "/lease/claim", json={}).json()["token"]
    headers = {"X-Task-Lease": token}
    body = "Proposal: " + "x" * 6000 + " FINAL COMPLETE DIFF"
    own_id = c.post(path + "/comments", headers=headers, json={"body": body}).json()["id"]
    pack = c.get(path + "/agent-work-pack").json()
    assert len(pack["comments"]) == 25
    assert pack["comments"][-1]["body_truncated"] is True
    assert c.get(path + "/comments").status_code == 409
    assert c.get(base + "/tasks/" + other + "/comments", headers=headers).status_code == 409
    assert c.get("/api/v1/projects/" + hidden + "/tasks/" + hidden_id + "/comments", headers=headers).status_code == 403

    # Exercise the actual MCP listing adapter with HTTP requests through the real FastAPI app.
    def upstream(method, url, body=None, lease_token=None):
        response = c.request(method, "/api/v1" + url, json=body,
                             headers={"X-Task-Lease": str(lease_token)} if lease_token else {})
        response.raise_for_status()
        return response.json()
    from projectboard import mcp_server
    monkeypatch.setattr(mcp_server, "request", upstream)
    page = mcp_server.list_comments(pid, tid, limit=25, lease_token=token)
    assert len(page["comments"]) == 25 and page["next_offset"] == 25
    last = mcp_server.list_comments(pid, tid, offset=page["next_offset"], limit=25, lease_token=token)
    assert last["next_offset"] is None
    assert last["comments"][-1]["id"] == own_id
    assert last["comments"][-1]["own"] is True and last["comments"][-1]["body"] == body
    expire(tid)
    assert c.get(path + "/comments", headers=headers).status_code == 409
    human()
    assert c.get(path + "/comments", params={"offset": 26}).json()[0]["body"] == body


def test_read_code_returns_immutable_source_and_rejects_bad_provider_revision(client, monkeypatch):
    c, ws, (pid,) = setup(client, monkeypatch)
    grant(c, ws, [pid])
    link(ws, pid, "team/app")
    monkeypatch.setenv("GITEA_BASE_URL", "https://git.test")
    monkeypatch.setenv("GITEA_TOKEN", "test")
    monkeypatch.setattr(code_routes, "session_factory", core.session_factory)
    calls = []

    class Client:
        def __init__(self, **kwargs):
            assert not kwargs["follow_redirects"] and not kwargs["trust_env"]
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def get(self, url, params=None, headers=None):
            calls.append((url, params))
            assert headers == {"Authorization": "token test"}
            if url.endswith("/branches/main"):
                return Response(200, {"commit": {"id": MAIN}})
            if "/git/commits/" in url:
                sha = url.rsplit("/", 1)[-1]
                if sha == MISSING:
                    return Response(404)
                return Response(200, {"sha": MAIN if sha == MISMATCH else sha})
            ref = params["ref"]
            data = ("dot" if ref == DOT else "main" if ref == MAIN else "unresolved").encode()
            return Response(200, {"type": "file", "size": len(data), "encoding": "base64",
                                  "content": base64.b64encode(data).decode()})

    monkeypatch.setattr(code_routes.httpx, "Client", Client)
    path = "/api/v1/projects/" + pid + "/tasks"
    tid = c.post(path, json={"title": "Review", "status": "ready"}).json()["id"]
    path += "/" + tid
    hermes()
    headers = {"X-Task-Lease": c.post(path + "/lease/claim", json={}).json()["token"]}
    code = path + "/code"
    dot = c.get(code, headers=headers, params={"path": "app.py", "ref": DOT}).json()
    assert dot["commit_sha"] == DOT and dot["content"] == "dot"
    head = c.get(code, headers=headers, params={"path": "app.py", "ref": "main"}).json()
    assert head["ref"] == "main" and head["commit_sha"] == MAIN and head["content"] == "main"
    assert c.get(code, headers=headers, params={"path": "app.py", "ref": MISSING}).status_code == 404
    assert c.get(code, headers=headers, params={"path": "app.py", "ref": MISMATCH}).status_code == 502
    assert not any(params and params["ref"] in {MISSING, MISMATCH} for _, params in calls)
    assert c.get(code, headers=headers, params={"path": "app.py", "ref": MAIN}).json()["content"] == "main"


def test_work_pack_pages_all_context_lists(client, monkeypatch):
    from uuid import UUID
    from projectboard.repository_models import ProjectRepository, Repository
    c, ws, (pid,) = setup(client, monkeypatch)
    grant(c, ws, [pid])
    base = "/api/v1/projects/" + pid
    tid = c.post(base + "/tasks", json={"title": "Review", "description": "x" * 6001, "status": "ready"}).json()["id"]
    path = base + "/tasks/" + tid
    human()
    with core.session_factory()() as db, db.begin():
        for i in range(26):
            repository = Repository(workspace_id=UUID(ws.rsplit("/", 1)[1]), provider="gitea",
                                    instance="https://git.test", external_id=str(i),
                                    full_name=f"team/repo{i:02}", default_branch="main", private=True)
            db.add(repository)
            db.flush()
            db.add(ProjectRepository(project_id=UUID(pid), repository_id=repository.id))
    for i in range(26):
        sub = c.post(base + "/tasks", json={"title": f"Child {i}", "status": "backlog"}).json()["id"]
        assert c.put(base + "/tasks/" + sub + "/relations", json={"parent_id": tid}).status_code == 200
    hermes()
    c.post(path + "/lease/claim", json={}).raise_for_status()
    first = c.get(path + "/agent-work-pack").json()
    assert first["description_truncated"] is True
    assert first["project"]["description_truncated"] is False
    assert first["next_offset"] == 25
    assert len(first["repositories"]) == len(first["subtasks"]) == 25
    last = c.get(path + "/agent-work-pack", params={"offset": first["next_offset"]}).json()
    assert last["next_offset"] is None
    assert [row["full_name"] for row in first["repositories"] + last["repositories"]] == [
        f"team/repo{i:02}" for i in range(26)]
    assert [row["title"] for row in first["subtasks"] + last["subtasks"]] == [
        f"Child {i}" for i in range(26)]
    assert last["task"]["id"] == tid


def test_long_descriptions_extend_work_pack_even_when_collections_empty(client, monkeypatch):
    from hashlib import sha256
    c, ws, _ = setup(client, monkeypatch, keys=())
    project_text = "é🌍" * 6200 + "PROJECT END"
    task_text = "abc" * 2000 + "TASK END"
    pid = c.post(ws+"/projects", json={"name": "Long context", "key": "LONG",
                "description": project_text}).json()["id"]
    grant(c, ws, [pid])
    base = "/api/v1/projects/"+pid+"/tasks"
    tid = c.post(base, json={"title": "Long instructions", "status": "ready", "description": task_text}).json()["id"]
    path = base+"/"+tid
    hermes()
    c.post(path+"/lease/claim", json={}).raise_for_status()
    pages = []
    offset = 0
    while offset is not None:
        assert len(pages) < 4
        result = c.get(path+"/agent-work-pack", params={"offset": offset})
        result.raise_for_status()
        page = result.json()
        assert page["task"]["description"] == task_text[:6000]
        assert page["project"]["description"] == project_text[:2000]
        assert page["description_truncated"] and page["project"]["description_truncated"]
        pages.append(page["description_pages"])
        offset = page["next_offset"]
    assert len(pages) == 3
    for name, text, limit in (("task", task_text, 6000), ("project", project_text, 6000)):
        cursor = 0
        chunks = []
        for page in pages:
            section = page[name]
            assert section["start"] == cursor
            assert section["sha256"] == sha256(text.encode("utf-8")).hexdigest()
            assert section["total_chars"] == len(text)
            assert len(section["content"]) <= limit
            cursor = section["end"]
            chunks.append(section["content"])
        assert cursor == len(text)
        assert "".join(chunks) == text
