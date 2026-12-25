"""PB-2006: a worker reads the code of its card's repositories while it holds the lease, and nothing else."""
import base64
from uuid import UUID

from test_core_api import client  # noqa: F401  (fixture)
from test_hermes_flow import grant, hermes, human, setup
from projectboard import code_routes, core

FILES = {
    "": [{"name": "src", "path": "src", "type": "dir", "size": 0},
         {"name": "README.md", "path": "README.md", "type": "file", "size": 6}],
    "README.md": {"type": "file", "size": 6, "encoding": "base64", "content": base64.b64encode(b"# App\n").decode()},
    "big.txt": {"type": "file", "size": 50_000, "encoding": "base64", "content": base64.b64encode(b"x" * 50_000).decode()},
    "logo.png": {"type": "file", "size": 4, "encoding": "base64", "content": base64.b64encode(b"\x89PNG\xff").decode()},
}


class Response:
    def __init__(self, status, body=None):
        self.status_code, self.body = status, body

    def json(self):
        return self.body


def fake_gitea(monkeypatch, calls):
    monkeypatch.setenv("GITEA_BASE_URL", "https://git.test")
    monkeypatch.setenv("GITEA_TOKEN", "test")

    class Client:
        def __init__(self, **kwargs):
            assert kwargs["follow_redirects"] is False and kwargs["trust_env"] is False

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, params=None, headers=None):
            assert headers == {"Authorization": "token test"}
            if url.endswith("/branches/main"):
                return Response(200, {"commit": {"id": "b" * 40}})
            calls.append((url, params["ref"]))
            path = url.split("/contents", 1)[1].lstrip("/")
            return Response(200, FILES[path]) if path in FILES else Response(404)

    monkeypatch.setattr(code_routes.httpx, "Client", Client)
    monkeypatch.setattr(code_routes, "session_factory", core.session_factory)


def link(ws, pid, name, instance="https://git.test"):
    from projectboard.repository_models import ProjectRepository, Repository
    with core.session_factory()() as db, db.begin():
        repo = Repository(workspace_id=UUID(ws.rsplit("/", 1)[1]), provider="gitea", instance=instance,
                          external_id=name, full_name=name, default_branch="main", private=True)
        db.add(repo)
        db.flush()
        db.add(ProjectRepository(project_id=UUID(pid), repository_id=repo.id))


def test_reads_directories_and_files_only_under_its_lease(client, monkeypatch):
    calls = []
    c, ws, (pid,) = setup(client, monkeypatch)
    fake_gitea(monkeypatch, calls)
    grant(c, ws, [pid])
    link(ws, pid, "team/app")
    base = "/api/v1/projects/" + pid
    tid = c.post(base + "/tasks", json={"title": "Build", "status": "ready"}).json()["id"]
    code = base + "/tasks/" + tid + "/code"

    hermes()
    assert c.get(code).status_code == 409  # no lease yet
    lease = {"X-Task-Lease": c.post(base + "/tasks/" + tid + "/lease/claim", json={}).json()["token"]}

    listing = c.get(code, headers=lease).json()
    assert listing["type"] == "dir" and listing["repository"] == "team/app" and listing["ref"] == "main"
    assert [row["path"] for row in listing["entries"]] == ["src", "README.md"]
    assert listing["commit_sha"] == "b" * 40
    assert calls[-1] == ("https://git.test/api/v1/repos/team/app/contents", "b" * 40)

    readme = c.get(code, headers=lease, params={"path": "README.md", "ref": "feature/x"}).json()
    assert readme["content"] == "# App\n" and readme["next_offset"] is None and readme["ref"] == "feature/x"
    first = c.get(code, headers=lease, params={"path": "big.txt"}).json()
    assert len(first["content"]) == 40_000 and first["next_offset"] == 40_000
    rest = c.get(code, headers=lease, params={"path": "big.txt", "offset": 40_000}).json()
    assert len(rest["content"]) == 10_000 and rest["next_offset"] is None

    assert c.get(code, headers=lease, params={"path": "logo.png"}).status_code == 415
    assert c.get(code, headers=lease, params={"path": "missing.py"}).status_code == 404
    for secret in (".env", "deploy/.env.production", "certs/server.key", "config/db_password.txt", "id_ed25519"):
        assert c.get(code, headers=lease, params={"path": secret}).status_code == 403, secret
    for bad in ("../other", "src/../../x", "/etc/passwd/..", "a//b"):
        assert c.get(code, headers=lease, params={"path": bad}).status_code == 422, bad
    assert c.get(code, headers=lease, params={"repository": "team/other"}).status_code == 404
    assert c.get(code, headers={"X-Task-Lease": "00000000-0000-0000-0000-000000000000"}).status_code == 409

    human()
    assert c.get(code).status_code == 403  # people read code in Gitea itself
    hermes()


def test_several_repositories_need_a_name_and_the_configured_instance(client, monkeypatch):
    c, ws, (pid,) = setup(client, monkeypatch)
    fake_gitea(monkeypatch, [])
    grant(c, ws, [pid])
    link(ws, pid, "team/app")
    link(ws, pid, "team/mirror", instance="https://elsewhere.test")
    base = "/api/v1/projects/" + pid
    tid = c.post(base + "/tasks", json={"title": "Build", "status": "ready"}).json()["id"]
    code = base + "/tasks/" + tid + "/code"
    hermes()
    lease = {"X-Task-Lease": c.post(base + "/tasks/" + tid + "/lease/claim", json={}).json()["token"]}
    ambiguous = c.get(code, headers=lease)
    assert ambiguous.status_code == 422 and "team/app" in ambiguous.json()["detail"]
    assert c.get(code, headers=lease, params={"repository": "TEAM/APP"}).json()["type"] == "dir"
    assert c.get(code, headers=lease, params={"repository": "team/mirror"}).status_code == 409
