"""Read-only native adapters; operator config is scoped to one integration."""
import os,hashlib,json
import ssl
from urllib.parse import urlsplit,quote
import httpx
from .integration_routes import EventInput


def projectbrain_evidence(client, base, target, prefix, headers):
    username = os.getenv(prefix + "USERNAME")
    password = os.getenv(prefix + "PASSWORD")
    csrf_token = None
    if username or password:
        if not username or not password:
            raise ValueError("Both ProjectBrain service account credentials are required")
        login = client.post(base + "/api/auth/login", json={"username": username, "password": password})
        login.raise_for_status()
        csrf_token = login.json()["data"]["csrfToken"]
        if not client.cookies.get("projectbrain_session") or not csrf_token:
            raise ValueError("ProjectBrain login did not establish a session")
        headers = {}

    path = base + "/api/projects/" + quote(target, safe="") + "/evidence"
    try:
        page = 1
        while True:
            response = client.get(path, params={"page": page, "pageSize": 100}, headers=headers)
            response.raise_for_status()
            data = response.json()["data"]
            if isinstance(data, list):
                yield from data
                break
            yield from data["items"]
            if not data["hasNextPage"]:
                break
            if not data["items"] or data["page"] != page:
                raise ValueError("Invalid ProjectBrain evidence pagination")
            page += 1
    finally:
        if csrf_token:
            try:
                client.post(base + "/api/auth/logout", headers={"X-CSRF-Token": csrf_token})
            except httpx.HTTPError:
                # The provider expires transient sessions if it is unavailable at logout.
                pass


def native_settings(source, iid):
    prefix="PROJECTBOARD_INTEGRATION_"+iid.hex.upper()+"_"
    base=os.environ[prefix+"URL"].rstrip("/")
    target=os.getenv(prefix+"TARGET","")
    parsed=urlsplit(base)
    if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment: raise ValueError("Trusted HTTPS URL required")
    if source!="modelforge" and (not target or target in {".",".."} or "/" in target): raise ValueError("Invalid target")
    return prefix,base,target


def fetch(source,iid):
    prefix,base,target=native_settings(source,iid)
    token=os.getenv(prefix+"TOKEN")
    headers={"Authorization":"Bearer "+token} if token else {}
    auth = None
    if source == "repopulse":
        username = os.getenv(prefix + "USERNAME")
        password = os.getenv(prefix + "PASSWORD")
        if username or password:
            if not username or not password or token:
                raise ValueError("RepoPulse Basic authentication requires a username and password without a bearer token")
            auth = httpx.BasicAuth(username, password)
    ca_file = os.getenv(prefix + "CA_FILE")
    verify = ssl.create_default_context(cafile=ca_file) if ca_file else True
    with httpx.Client(timeout=20,follow_redirects=False,trust_env=False,verify=verify,auth=auth) as client:
        def get(path):
            r=client.get(base+path,headers=headers)
            r.raise_for_status()
            return r.json()
        rows=[]
        if source=="repopulse":
            scans=get("/api/v1/repositories/"+quote(target,safe="")+"/scans?limit=1")
            if scans:
                report=get("/api/v1/repositories/"+quote(target,safe="")+"/scans/"+quote(str(scans[0]["id"]),safe=""))
                for f in report["findings"]:
                    if not f.get("suppressed"):
                        rows.append(("finding",str(f["code"]),str(f["message"]),str(f.get("path") or ""),f))
        elif source=="servicemap":
            for e in get("/api/v1/events?limit=100&service_id="+quote(target,safe="")):
                rows.append(("incident",str(e.get("event_type","Service event")),str(e.get("message","")),str(e["id"]),e))
        elif source=="projectbrain":
            for e in projectbrain_evidence(client, base, target, prefix, headers):
                rows.append(("evidence",str(e.get("title") or e.get("source") or "ProjectBrain evidence"),str(e.get("summary") or e.get("reason") or ""),str(e["id"]),e))
        elif source=="modelforge":
            health = get("/api/v1/health/ready")
            health.pop("timestamp", None)
            rows.append(("model_status","ModelForge control plane readiness",json.dumps(health,sort_keys=True),"/api/v1/health/ready",health))
        else: raise ValueError("Native adapter not verified")
    return [EventInput(external_id=hashlib.sha256(json.dumps([kind,raw],sort_keys=True).encode()).hexdigest(),kind=kind,title=title[:300],summary=summary[:10000],reference=ref[:2000]) for kind,title,summary,ref,raw in rows]
