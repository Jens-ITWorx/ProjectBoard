from types import SimpleNamespace
import httpx
import pytest
from projectboard import attestation


@pytest.mark.parametrize("required_state,combined_state,expected", [
    ("success", "success", True),
    ("failure", "failure", False),
    ("failure", "success", False),
    ("pending", "success", False),
])
def test_gitea_context_status(monkeypatch, required_state, combined_state, expected):
    sha = "b" * 40

    def handle(request):
        if request.url.path.endswith("/statuses"):
            payload = [
                {"context": "Foundation / backend", "status": required_state},
                {"context": "Foundation / backend", "status": "success"},
            ]
        elif request.url.path.endswith("/status"):
            payload = {"state": combined_state}
        else:
            payload = {"sha": sha}
        return httpx.Response(200, json=payload)

    client = httpx.Client(transport=httpx.MockTransport(handle))
    monkeypatch.setattr(attestation.httpx, "Client", lambda **kwargs: client)
    provider = SimpleNamespace(base="https://git.example", token="test")
    assert bool(attestation.attest(provider, "owner/repo", sha, "ci", ["Foundation / backend"])) is expected


def test_ci_policy_is_repository_scoped(monkeypatch):
    monkeypatch.setenv("VERIFICATION_REQUIRED_CI_CONTEXTS", "legacy")
    monkeypatch.setenv("VERIFICATION_CI_REPOSITORY_CONTEXTS", '{"gitea:owner/repo":["backend","compose"]}')
    assert attestation.ci_requirements("gitea", "Owner/Repo") == ("backend", "compose")
    assert attestation.ci_requirements("gitea", "Owner/Other") == ()
    monkeypatch.setenv("VERIFICATION_CI_REPOSITORY_CONTEXTS", "")
    assert attestation.ci_requirements("gitea", "Owner/Other") == ("legacy",)

def test_required_contexts(monkeypatch):
    sha="a"*40
    class Client:
        def __init__(self,**kwargs): pass
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def get(self,url,**kwargs):
            payload=([{"context":"backend","state":"success"}] if url.endswith("/statuses") else {"state":"success"} if url.endswith("/status") else {"sha":sha})
            return httpx.Response(200,json=payload,request=httpx.Request("GET",url))
    monkeypatch.setattr(attestation.httpx,"Client",Client)
    provider=SimpleNamespace(base="https://api.github.com",token="test")
    assert attestation.attest(provider,"owner/repo",sha,"commit")["sha"]==sha
    assert not attestation.attest(provider,"owner/repo",sha,"ci")
    assert not attestation.attest(provider,"owner/repo",sha,"ci",["frontend"])
    assert attestation.attest(provider,"owner/repo",sha,"ci",["backend"])["contexts"]=={"backend":"success"}
