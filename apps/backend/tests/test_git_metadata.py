import pytest
from projectboard.git_metadata import normalize,fetch_metadata

def test_normalization():
    assert normalize("commits",{"sha":"abc","commit":{"message":"PB-0001 fix"}})["external_id"]=="abc"
    assert normalize("pulls",{"number":1,"title":"Fix","state":"open"})["state"]=="open"
    assert normalize("releases",{"id":2,"tag_name":"v1"})["title"]=="v1"

def test_invalid_kind():
    with pytest.raises(ValueError):
        fetch_metadata(None,"owner/repo","invalid")
    with pytest.raises(ValueError):
        fetch_metadata(None,"../repo","commits")

def test_pagination(monkeypatch):
    from projectboard import git_metadata
    seen=[]
    def fetch(provider,name,kind,page):
        seen.append(page)
        return [{}]* (50 if page==1 else 2)
    monkeypatch.setattr(git_metadata,"fetch_metadata",fetch)
    assert [len(p) for p in git_metadata.pages(None,"owner/repo","commits")]==[50,2]
    assert seen==[1,2]

def test_retry_transient(monkeypatch):
    import httpx
    from types import SimpleNamespace
    from projectboard import git_metadata
    calls=[]
    class Client:
        def __init__(self,**kwargs): pass
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def get(self,url,**kwargs):
            calls.append(url)
            return httpx.Response(503 if len(calls)==1 else 200,json=[],request=httpx.Request("GET",url))
    monkeypatch.setattr(git_metadata.httpx,"Client",Client)
    monkeypatch.setattr(git_metadata.time,"sleep",lambda _:None)
    assert git_metadata.fetch_metadata(SimpleNamespace(base="https://git.example",token="test"),"owner/repo","commits")==[]
    assert len(calls)==2
