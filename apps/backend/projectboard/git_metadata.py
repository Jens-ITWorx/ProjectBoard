import httpx
import time
from urllib.parse import quote
from .worker_http import worker_json

def fetch_metadata(provider, full_name, kind, page=1, *, client=None, sha=None):
    if kind not in {"commits","pulls","releases"}:
        raise ValueError("Unsupported metadata kind")
    parts=full_name.split("/")
    if len(parts)!=2 or any(not p or p in {".",".."} for p in parts):
        raise ValueError("Invalid repository name")
    path="/".join(quote(p,safe="") for p in parts)
    github=provider.base=="https://api.github.com"
    prefix="/repos/" if github else "/api/v1/repos/"
    headers={"Authorization":("Bearer " if github else "token ")+provider.token}
    params={"page":page,"per_page" if github else "limit":50}
    if kind=="pulls": params["state"]="all"
    if kind=="commits" and sha:
        params["sha"]=sha
    url=provider.base+prefix+path+"/"+kind
    if client is not None:
        rows = worker_json(client, "GET", url, headers=headers, params=params, revalidate=page == 1 and not sha)
        if not isinstance(rows, list) or len(rows) > 50:
            raise ValueError("Invalid metadata page")
        return rows
    with httpx.Client(timeout=15,follow_redirects=False,trust_env=False) as client:
        for attempt in range(3):
            try:
                response=client.get(url,headers=headers,params=params)
                if response.status_code not in {429,500,502,503,504} or attempt==2:
                    return metadata_rows(response)
                delay=response.headers.get("Retry-After","")
                time.sleep(min(60,int(delay)) if delay.isdigit() else 2**attempt)
            except httpx.TransportError:
                if attempt==2: raise
                time.sleep(2**attempt)

def repository_available(provider, full_name, client):
    """Whether the token can read the repository itself, to tell a disabled unit from a missing repository."""
    path = "/".join(quote(part, safe="") for part in full_name.split("/"))
    github = provider.base == "https://api.github.com"
    url = provider.base + ("/repos/" if github else "/api/v1/repos/") + path
    try:
        worker_json(client, "GET", url,
                    headers={"Authorization": ("Bearer " if github else "token ") + provider.token})
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in {401, 403, 404, 410, 451}:
            return False
        raise
    return True

def metadata_rows(response):
    response.raise_for_status()
    rows=response.json()
    if not isinstance(rows,list): raise ValueError("Invalid provider response")
    return rows

def pages(provider,name,kind):
    for page in range(1,1001):
        rows=fetch_metadata(provider,name,kind,page)
        yield rows
        if len(rows)<50: return
    raise ValueError("Metadata pagination safety limit reached")

def normalize(kind,row):
    if kind=="commits":
        return {"external_id":row["sha"],"title":row["commit"]["message"][:500],"state":""}
    if kind=="pulls":
        return {"external_id":str(row["number"]),"title":row["title"][:500],"state":row["state"]}
    if kind=="releases":
        return {"external_id":str(row["id"]),"title":(row.get("name") or row["tag_name"])[:500],"state":"draft" if row.get("draft") else "published"}
    raise ValueError("Unsupported metadata kind")
