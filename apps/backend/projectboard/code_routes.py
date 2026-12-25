"""PB-2006: read the code of a card's repositories while holding its lease.

A worker gets a directory listing or a text file from a repository linked to the card's project, through the
administrator's Gitea instance and token. It needs a valid lease on the task, so it reads only while it works on
the card, only repositories the workspace's owners and admins linked, and never files that look like secrets.
"""
import base64
import re
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from threading import Lock
from urllib.parse import quote
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import select, update

from . import responses as out
from .agent_models import Agent, Lease
from .auth import hermes, identity
from .core import READ, get_project
from .core_models import Task
from .database import session_factory
from .execution_lanes import lane_of, pause_reason
from .lease_guard import enforce_lease
from .repository_models import ProjectRepository, Repository

router = APIRouter(prefix="/api/v1")
CHUNK = 40_000
MAX_FILE = 1_000_000
MAX_ENTRIES = 300
SAFE_PATH = re.compile(r"[A-Za-z0-9._@+/ -]{0,400}")
MISSING_HINT = 1500  # characters of folder listing in a "not found" answer
MAX_PARENTS = 6
# Reading keeps the claim alive for at least this long: a worker that studies code is working on the card.
LEASE_AFTER_READ = timedelta(minutes=10)

# Folders whose whole content is off limits.
SECRET_FOLDERS = {"secrets", "secret", ".secrets", "credentials", ".credentials", ".ssh", ".aws", ".azure", ".gnupg", ".kube"}
# Files that hold credentials by convention.
SECRET_FILES = {".npmrc", ".yarnrc.yml", ".pypirc", ".netrc", "_netrc", ".htpasswd", ".pgpass", ".my.cnf", ".git-credentials",
                ".dockercfg", ".dockerconfigjson", ".s3cfg", ".boto", ".vault-token", "kubeconfig"}
SECRET_NAME = re.compile(
    r"\.env(\..*)?|.*\.env|id_[a-z0-9]+|.*\.(pem|key|p12|pfx|jks|keystore|kdbx|ppk|tfvars|kubeconfig)|.*\.tfstate(\..*)?|.*\.tfvars\.json")
SENSITIVE_WORD = re.compile(r"secret|credential|password|passwd|token")
# Code about tokens or passwords is ordinary source. A file that is itself called "secrets" or "credentials" is not.
SOURCE = re.compile(r"(?!(secrets?|credentials?|passwords?)\.).*\.(py|pyi|ts|tsx|js|jsx|mjs|cjs|rs|go|java|kt|cs|fs|rb|php|swift|"
                    r"c|h|cc|cpp|hpp|scala|dart|vue|svelte|css|scss|html|sql|md|mdx|rst|proto|graphql)")


def secret_path(path):
    """True for files that usually hold credentials, judged on every part of the path and not only on the file name."""
    parts = path.lower().split("/")
    name = parts[-1]
    if any(part in SECRET_FOLDERS for part in parts) or name in SECRET_FILES or SECRET_NAME.fullmatch(name):
        return True
    if parts[-2:] == [".docker", "config.json"]:
        return True
    return bool(SENSITIVE_WORD.search(name)) and not SOURCE.fullmatch(name)


class TextCache:
    """Recently read files at a fixed commit, so the next chunk of a large file is not downloaded again. The caller has
    already checked the lease and the link; entries are immutable and expire quickly, in case access is withdrawn."""

    def __init__(self, entries=16, seconds=120):
        self.entries, self.seconds, self.items, self.lock = entries, seconds, OrderedDict(), Lock()

    def get(self, key):
        with self.lock:
            stored, text = self.items.get(key, (None, None))
            if stored is None or time.monotonic() - stored > self.seconds:
                self.items.pop(key, None)
                return None
            self.items.move_to_end(key)
            return text

    def put(self, key, text):
        with self.lock:
            self.items[key] = (time.monotonic(), text)
            self.items.move_to_end(key)
            while len(self.items) > self.entries:
                self.items.popitem(last=False)


texts = TextCache()


def clean_path(path):
    path = path.strip().strip("/")
    parts = path.split("/") if path else []
    if not SAFE_PATH.fullmatch(path) or any(part in {"", ".", ".."} for part in parts):
        raise HTTPException(422, "Use a relative path inside the repository")
    if path and secret_path(path):
        raise HTTPException(403, "Secret-like files are not served")
    return path


def gitea():
    from .git_provider import GiteaProvider
    try:
        return GiteaProvider()
    except (KeyError, ValueError):
        raise HTTPException(503, "No Gitea instance configured") from None


def repository_url(provider, full_name):
    return provider.base + "/api/v1/repos/" + "/".join(quote(part, safe="") for part in full_name.split("/"))


def gitea_get(client, provider, url, **options):
    """One request to Gitea; a slow or unreachable Gitea is reported as such and not as a failure of this API."""
    try:
        return client.get(url, headers={"Authorization": "token " + provider.token}, **options)
    except httpx.TimeoutException:
        raise HTTPException(504, "Gitea did not answer in time; try again") from None
    except httpx.HTTPError:
        raise HTTPException(502, "Gitea could not be reached; try again") from None


def resolve_review_ref(provider, full_name, ref, default_branch):
    """Pin default-branch reads and verify explicit full SHA reads before fetching content.
    Other historical symbolic refs remain readable but are not advertised as immutable evidence."""
    root = repository_url(provider, full_name)
    if ref != default_branch and not re.fullmatch(r"[a-fA-F0-9]{40}", ref):
        return None
    if ref == default_branch and any(part in {"", ".", ".."} for part in ref.split("/")):
        raise HTTPException(422, "Invalid default branch")
    with httpx.Client(timeout=20, follow_redirects=False, trust_env=False) as client:
        if ref == default_branch:
            response = gitea_get(client, provider, root + "/branches/" + quote(ref, safe=""))
        else:
            response = gitea_get(client, provider, root + "/git/commits/" + ref.lower())
        if response.status_code == 404:
            raise HTTPException(404, "Code revision not found")
        if response.status_code >= 400:
            raise HTTPException(502, "Gitea could not verify the code revision")
        try:
            data = response.json()
            sha = data["commit"]["id"] if ref == default_branch else data["sha"]
        except (ValueError, KeyError, TypeError):
            raise HTTPException(502, "Gitea returned an invalid code revision") from None
        if not isinstance(sha, str) or not re.fullmatch(r"[a-fA-F0-9]{40}", sha):
            raise HTTPException(502, "Gitea returned an invalid code revision")
        if ref != default_branch and sha.lower() != ref.lower():
            raise HTTPException(502, "Gitea returned a different code revision")
        return sha.lower()


def missing(path, folder, entries):
    """What does exist nearest to a path that does not, most similar names first, so a worker need not guess again."""
    wanted = path[len(folder):].lstrip("/").split("/")[0].lower()
    names = [entry["name"] + ("/" if entry["type"] == "dir" else "") for entry in entries]
    names.sort(key=lambda name: (-SequenceMatcher(None, wanted, name.rstrip("/").lower()).ratio(), name))
    text = f"Path not found at this ref. {folder or 'The repository root'} contains: "
    listed = []
    for name in names:
        if len(text) + sum(len(item) + 2 for item in listed) + len(name) > MISSING_HINT:
            break
        listed.append(name)
    return text + ", ".join(listed) + (", ..." if len(listed) < len(names) else "")


def fetch(provider, full_name, path, ref):
    root = repository_url(provider, full_name) + "/contents"

    def contents(client, target):
        url = root + ("/" + "/".join(quote(part, safe="") for part in target.split("/")) if target else "")
        response = gitea_get(client, provider, url, params={"ref": ref})
        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            raise HTTPException(502, "Gitea refused the request")
        try:
            return response.json()
        except ValueError:
            raise HTTPException(502, "Gitea returned an invalid answer") from None

    with httpx.Client(timeout=20, follow_redirects=False, trust_env=False) as client:
        found = contents(client, path)
        if found is not None:
            return found
        folder = path
        for _ in range(MAX_PARENTS):
            if not folder:
                break
            folder = folder.rpartition("/")[0]
            listing = contents(client, folder)
            if isinstance(listing, list):
                raise HTTPException(404, missing(path, folder, listing))
    raise HTTPException(404, "Path not found at this ref")


def keep_lease(db, task_id, subject, token, workspace_id):
    """Extend the reader's own valid lease. One conditional statement: it can neither revive a lapsed lease nor shorten one."""
    now = datetime.now(timezone.utc)
    holder = select(Agent.id).where(Agent.workspace_id == workspace_id, Agent.subject == subject).scalar_subquery()
    db.execute(update(Lease).where(Lease.task_id == task_id, Lease.agent_id == holder, Lease.token == UUID(token),
                                   Lease.expires_at > now, Lease.expires_at < now + LEASE_AFTER_READ)
               .values(expires_at=now + LEASE_AFTER_READ).execution_options(synchronize_session=False))


def choose(linked):
    """The repository a call without a name means: the only one, or the only one that is not a public copy."""
    if len(linked) > 1:
        working = [item for item in linked if not item.full_name.lower().endswith("-public")]
        if len(working) == 1:
            return working[0]
        raise HTTPException(422, "Name the repository: " + ", ".join(item.full_name for item in linked[:10]))
    return linked[0]


@router.get("/projects/{pid}/tasks/{tid}/code", responses=out.returns(out.CodeFolder | out.CodeFile))
def read_code(pid: UUID, tid: UUID, path: str = Query("", max_length=400), repository: str = Query("", max_length=500),
              ref: str = Query("", max_length=255), offset: int = Query(0, ge=0, le=MAX_FILE),
              subject: str = Depends(identity), x_task_lease: str | None = Header(None)):
    path = clean_path(path)
    if ref and not re.fullmatch(r"[A-Za-z0-9._/-]{1,255}", ref):
        raise HTTPException(422, "Invalid ref")
    with session_factory()() as db, db.begin():
        project = get_project(db, pid, subject, READ)
        priority = db.scalar(select(Task.priority).where(Task.id == tid, Task.project_id == pid))
        if priority is None:
            raise HTTPException(404, "Task not found")
        enforce_lease(db, project, tid, subject, x_task_lease, agent_required=True)
        linked = list(db.scalars(select(Repository).join(ProjectRepository, ProjectRepository.repository_id == Repository.id)
                                 .where(ProjectRepository.project_id == pid).order_by(Repository.full_name)))
        # A paused lane winds down: the worker may finish its call, but reading no longer keeps the card.
        paused = hermes(subject) and pause_reason(db, project.workspace_id, lane_of(priority)) is not None
        db.expunge_all()
        if not paused:
            keep_lease(db, tid, subject, x_task_lease, project.workspace_id)
    if repository:
        linked = [item for item in linked if item.full_name.lower() == repository.lower()]
    if not linked:
        raise HTTPException(404, "No linked repository with that name")
    repo = choose(linked)
    provider = gitea()
    if repo.provider != "gitea" or repo.instance.rstrip("/") != provider.base:
        raise HTTPException(409, "Only repositories on the configured Gitea instance can be read")
    ref = ref or repo.default_branch
    commit_sha = resolve_review_ref(provider, repo.full_name, ref, repo.default_branch)
    base = {"repository": repo.full_name, "ref": ref, "commit_sha": commit_sha, "path": path}
    cached = (provider.base, repo.full_name, commit_sha, path)
    text = texts.get(cached) if commit_sha else None
    if text is not None:
        return {**base, **chunk(text, offset)}
    data = fetch(provider, repo.full_name, path, commit_sha or ref)
    if isinstance(data, list):
        entries = [{"name": item["name"], "path": item["path"], "type": item["type"], "size": item.get("size", 0)}
                   for item in data[:MAX_ENTRIES]]
        return {**base, "type": "dir", "entries": entries, "entries_truncated": len(data) > MAX_ENTRIES}
    if data.get("type") != "file":
        raise HTTPException(422, "Only directories and regular files can be read")
    if data.get("size", 0) > MAX_FILE or data.get("encoding") != "base64":
        raise HTTPException(413, "File too large to read here")
    try:
        text = base64.b64decode(data.get("content") or "").decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(415, "Binary file") from None
    if commit_sha:
        texts.put(cached, text)
    return {**base, **chunk(text, offset)}


def chunk(text, offset):
    following = offset + CHUNK if offset + CHUNK < len(text) else None
    return {"type": "file", "size": len(text), "offset": offset, "content": text[offset:offset + CHUNK], "next_offset": following}
