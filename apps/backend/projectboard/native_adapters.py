"""Read-only native adapters; operator config is scoped to one integration."""
import os,hashlib,json
from array import array
import ssl
import time
from tempfile import SpooledTemporaryFile
from pydantic import TypeAdapter
from contextlib import closing
from urllib.parse import urlsplit,quote
import httpx
from .worker_inputs import EventInput
from .worker_http import worker_json

MAX_BATCH_BYTES = 64 * 1024 * 1024
MAX_EVENTS = 10_000
MAX_PAGES = 1_000


MEMORY_BYTES = 2 * 1024 * 1024
EVENT_JSON = TypeAdapter(EventInput)


class PackedPoll:
    """A comma-separated run of encoded events with compact end offsets."""
    def __init__(self):
        self.body = SpooledTemporaryFile(max_size=MEMORY_BYTES, mode="w+b")
        self.ends = array("I")

    def append_encoded(self, body):
        if self.ends:
            self.body.write(b",")
        self.body.write(body)
        self.ends.append(self.body.tell())

    def __len__(self):
        return len(self.ends)

    def chunks(self, max_rows=512, max_bytes=256 * 1024):
        """One sequential read per batch. A single event is never split."""
        if max_rows < 1 or max_bytes < 3:
            raise ValueError("Invalid poll limits")
        self.body.seek(0)
        first = 0
        while first < len(self.ends):
            start = self.ends[first - 1] + 1 if first else 0
            last = first
            while (last + 1 < min(len(self.ends), first + max_rows)
                   and self.ends[last + 1] - start + 2 <= max_bytes):
                last += 1
            size = self.ends[last] - start
            if first and self.body.read(1) != b",":
                raise OSError("Truncated poll")
            data = self.body.read(size)
            if len(data) != size:
                raise OSError("Truncated poll")
            yield last - first + 1, data
            first = last + 1

    def __iter__(self):
        # Only the SQLite fallback and contract tests need separate fields.
        for _, body in self.chunks(max_rows=1):
            event = json.loads(body)
            yield event["external_id"], event["kind"], body

    def close(self):
        self.body.close()


def projectbrain_evidence(client, base, target, prefix, headers, deadline=None, page_cache=None):
    username = os.getenv(prefix + "USERNAME")
    password = os.getenv(prefix + "PASSWORD")
    csrf_token = None
    if username or password:
        if not username or not password:
            raise ValueError("Both ProjectBrain service account credentials are required")
        csrf_token = worker_json(client, "POST", base + "/api/auth/login",
                                 json={"username": username, "password": password})["data"]["csrfToken"]
        if not client.cookies.get("projectbrain_session") or not csrf_token:
            raise ValueError("ProjectBrain login did not establish a session")
        headers = {}

    path = base + "/api/projects/" + quote(target, safe="") + "/evidence"
    try:
        page = 1
        while True:
            # A validator covers only this page. Always follow pagination,
            # including after a 304. Never reuse session-authenticated pages.
            eligible = (page_cache is not None and page <= 4 and not username and not password
                        and bool(headers.get("Authorization")) and not client.cookies)
            data = worker_json(client, "GET", path, deadline=deadline, params={"page": page, "pageSize": 100},
                               headers=headers, revalidate=eligible, cache_scope=prefix,
                               page_cache=page_cache)["data"]
            if isinstance(data, list):
                yield from data
                break
            yield from data["items"]
            if not data["hasNextPage"]:
                break
            if page >= MAX_PAGES or not data["items"] or data["page"] != page:
                raise ValueError("Invalid ProjectBrain evidence pagination")
            del data
            page += 1
    finally:
        if csrf_token:
            try:
                with client.stream("POST", base + "/api/auth/logout", headers={"X-CSRF-Token": csrf_token}):
                    pass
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


def fetch(source, iid, *, packed=False, page_cache=None):
    events = PackedPoll() if packed else []
    try:
        _fetch(source, iid, events, packed, page_cache)
        return events
    except BaseException:
        if packed:
            events.close()
        raise


def external_key(kind, raw):
    # Avoid materializing both the full escaped document and its byte copy
    # when long text fields dominate. Preserve Python canonical separators.
    if isinstance(raw, dict) and any(isinstance(v, str) and len(v) > 8192 for v in raw.values()):
        digest = hashlib.sha256()
        for part in json.JSONEncoder(sort_keys=True).iterencode([kind, raw]):
            for offset in range(0, len(part), 32768):
                digest.update(part[offset:offset + 32768].encode("ascii"))
        return digest.hexdigest()
    return hashlib.sha256(json.dumps([kind, raw], sort_keys=True).encode()).hexdigest()


def _fetch(source, iid, events, packed, page_cache):
    deadline = time.monotonic() + 120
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
            return worker_json(client, "GET", base + path, headers=headers, deadline=deadline)
        batch_bytes = 2  # JSON array brackets

        def append(kind, title, summary, reference, raw):
            nonlocal batch_bytes
            if time.monotonic() >= deadline:
                raise TimeoutError("Poll deadline")
            if len(events) >= MAX_EVENTS:
                raise ValueError("Integration event limit exceeded")
            external_id = external_key(kind, raw)
            event = EventInput(external_id=external_id, kind=kind, title=title[:300],
                                     summary=summary[:10000], reference=reference[:2000])
            encoded = EVENT_JSON.dump_json(event)
            batch_bytes += len(encoded) + bool(events)
            if batch_bytes > MAX_BATCH_BYTES:
                raise ValueError("Integration batch byte limit exceeded")
            # Keep the byte-budgeted representation until publication. Wide
            # Unicode in one field must not widen a whole poll in memory.
            if packed:
                events.append_encoded(encoded)
            else:
                events.append(event)

        if source=="repopulse":
            scans=get("/api/v1/repositories/"+quote(target,safe="")+"/scans?limit=1")
            if scans:
                report=get("/api/v1/repositories/"+quote(target,safe="")+"/scans/"+quote(str(scans[0]["id"]),safe=""))
                for f in report["findings"]:
                    if not f.get("suppressed"):
                        append("finding",str(f["code"]),str(f["message"]),str(f.get("path") or ""),f)
        elif source=="servicemap":
            for e in get("/api/v1/events?limit=100&service_id="+quote(target,safe="")):
                append("incident",str(e.get("event_type","Service event")),str(e.get("message","")),str(e["id"]),e)
        elif source=="projectbrain":
            with closing(projectbrain_evidence(client, base, target, prefix, headers, deadline, page_cache)) as evidence:
                for e in evidence:
                    append("evidence",str(e.get("title") or e.get("source") or "ProjectBrain evidence"),str(e.get("summary") or e.get("reason") or ""),str(e["id"]),e)
                    del e
        elif source=="modelforge":
            health = get("/api/v1/health/ready")
            health.pop("timestamp", None)
            append("model_status","ModelForge control plane readiness",json.dumps(health,sort_keys=True),"/api/v1/health/ready",health)
        else: raise ValueError("Native adapter not verified")
