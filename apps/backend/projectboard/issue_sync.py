"""Two-way synchronization between ProjectBoard tasks and Gitea issues.

Each linked task keeps a snapshot of the state both sides last agreed on. A pass compares the
task (local) and the issue (remote) with that snapshot field by field: a side that differs from
the snapshot changed, the other side receives the change, and the snapshot moves to the merged
state. A write therefore never comes back as a change (no echo loop). When both sides changed the
same field, ProjectBoard wins and the conflict is recorded.

Changes from Gitea pass the same gates as the API, and Gitea never finishes a task (PB-2102). Closing
or cancelling an issue asks for that: the task moves to Verification and the issue stays closed until
a person decides in ProjectBoard. When a gate refuses the move, for example because an execution is
still running, the task keeps its status and the issue follows it.

Markers in issue and comment text are trusted only when this sync's own account wrote them; anyone
who can open an issue can type one.
"""
import logging
from tempfile import SpooledTemporaryFile
from contextlib import contextmanager
import time
import os
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlsplit
from uuid import UUID

import httpx
from sqlalchemy import delete, bindparam, case, cast, func, or_, select, text, type_coerce, update

from .worker_http import worker_json
from .context_changes import ContextChange
from .verification_engine import restart_verification, status_error
from .core_models import Project, Task
from .database import session_factory
from .execution_models import HermesExecution, TaskWorkType
from .issue_models import IssueSync, TaskComment, TaskIssueLink
from .repository_models import Repository
from .task_details import ChecklistItem

log = logging.getLogger(__name__)

STATUSES = ("inbox", "backlog", "ready", "in_progress", "verification", "done", "cancelled")
OPEN_STATUSES = {"inbox", "backlog", "ready", "in_progress"}
CLOSED_STATUSES = {"done", "cancelled"}
LABEL_PREFIX = "status/"
LABEL_COLORS = {"inbox": "#c5def5", "backlog": "#bfd4f2", "ready": "#0e8a16", "in_progress": "#fbca04",
                "verification": "#5319e7", "done": "#1d76db", "cancelled": "#cccccc"}
CHECKLIST_START = "<!-- projectboard:checklist -->"
CHECKLIST_END = "<!-- /projectboard:checklist -->"
TASK_MARKER = re.compile(r"^<!-- projectboard:task ([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}) -->.*$", re.MULTILINE)
COMMENT_MARKER = "<!-- projectboard:comment {} -->"
COMMENT_TAG = re.compile(r"<!-- projectboard:comment [0-9a-f-]{36} -->")
ISSUE_URL = re.compile(r"/issues/(\d+)/?$")
CHECK_LINE = re.compile(r"^\s*[-*] \[([ xX])\] (.+?)\s*$")
TITLE_LIMIT = 255
DESCRIPTION_LIMIT = 20000
CHECKLIST_LIMIT = 200
PAGE_SIZE = 50
MAX_PAGES = 20
LEASE = timedelta(minutes=10)
FIELDS = ("title", "description", "status", "closed", "checklist")


# ---------------------------------------------------------------- state and merge

def desired_closed(status, closed):
    if status in CLOSED_STATUSES:
        return True
    if status in OPEN_STATUSES:
        return False
    return bool(closed)  # Verification keeps whatever the issue currently shows.


def normalize_text(value):
    return (value or "").replace("\r\n", "\n").strip()


def render_body(description, checklist, task_id, key):
    parts = [normalize_text(description)] if normalize_text(description) else []
    if checklist:
        lines = [f"- [{'x' if done else ' '}] {title}" for title, done in checklist]
        parts.append("\n".join([CHECKLIST_START, *lines, CHECKLIST_END]))
    parts.append(f"<!-- projectboard:task {task_id} --> ProjectBoard {key}")
    return "\n\n".join(parts)


def parse_body(body):
    """Return (description, checklist or None when the managed block is absent, task id or None)."""
    text = (body or "").replace("\r\n", "\n")
    marker = TASK_MARKER.search(text)
    task_id = UUID(marker.group(1)) if marker else None
    text = TASK_MARKER.sub("", text)
    checklist = None
    start, end = text.find(CHECKLIST_START), text.find(CHECKLIST_END)
    if start != -1 and end > start:
        block = text[start + len(CHECKLIST_START):end]
        checklist = []
        for line in block.split("\n"):
            match = CHECK_LINE.match(line)
            if match and len(checklist) < CHECKLIST_LIMIT:
                checklist.append([match.group(2)[:300], match.group(1) != " "])
        text = text[:start] + text[end + len(CHECKLIST_END):]
    description = re.sub(r"\n{3,}", "\n\n", text).strip()[:DESCRIPTION_LIMIT]
    return description, checklist, task_id


def checklist_rows(db, task_id):
    return db.execute(select(ChecklistItem.id, ChecklistItem.title, ChecklistItem.done)
                      .where(ChecklistItem.task_id == task_id).order_by(*ChecklistItem.in_order())).all()


def task_state(db, task, base=None, *, items=None):
    if items is None:
        items = checklist_rows(db, task.id)
    return {
        "title": task.title[:TITLE_LIMIT],
        "description": normalize_text(task.description)[:DESCRIPTION_LIMIT],
        "status": task.status,
        "closed": desired_closed(task.status, (base or {}).get("closed", False)),
        "checklist": [[item.title, item.done] for item in items],
    }


def issue_status_labels(issue):
    names = {label.get("name") for label in issue.get("labels") or [] if isinstance(label, dict)}
    return [status for status in STATUSES if LABEL_PREFIX + status in names]


def issue_state(issue, base=None):
    description, checklist, _ = parse_body(issue.get("body"))
    closed = issue.get("state") == "closed"
    labels = issue_status_labels(issue)
    if len(labels) == 1:
        status = labels[0]
    elif base is not None:
        status = base["status"]
    else:
        status = "done" if closed else "inbox"
    label_changed = base is None or status != base["status"]
    if base is not None and closed != base["closed"] and not label_changed:
        # The issue was closed or reopened without a label change: map the state change itself.
        if closed and status not in CLOSED_STATUSES:
            status = "done"
        elif not closed and status in CLOSED_STATUSES:
            status = "backlog"
    return {
        "title": (issue.get("title") or "")[:TITLE_LIMIT],
        "description": description,
        "status": status,
        "closed": desired_closed(status, closed),
        "checklist": checklist if checklist is not None else (base["checklist"] if base is not None else []),
    }


def merge_checklist(base, local, remote):
    titles = [title for title, _ in base]
    if titles == [title for title, _ in local] == [title for title, _ in remote]:
        merged = []
        for (title, b), (_, l), (_, r) in zip(base, local, remote):
            merged.append([title, r if l == b else l])
        return merged, any(l != b and r != b and l != r for (_, b), (_, l), (_, r) in zip(base, local, remote))
    return local, True


def merge(base, local, remote):
    merged, conflicts = {}, []
    for field in FIELDS:
        b, l, r = base.get(field), local[field], remote[field]
        if l == r or r == b:
            merged[field] = l
        elif l == b:
            merged[field] = r
        elif field == "checklist":
            merged[field], conflict = merge_checklist(b or [], l, r)
            if conflict:
                conflicts.append(field)
        else:
            merged[field] = l
            conflicts.append(field)
    merged["closed"] = desired_closed(merged["status"], merged["closed"])
    return merged, conflicts


# ---------------------------------------------------------------- applying to ProjectBoard

def match_checklist(checklist, items):
    """PB-2102: which stored row each line is. A line keeps the row with its title, wherever it moved. A line with a
    new title is a rename when the row at its place lost its title, and otherwise a new item (None)."""
    left = {}
    for item in items:
        left.setdefault(item.title, []).append(item)
    rows = [left[title].pop(0) if left.get(title) else None for title, _ in checklist]
    gone = {item.id for same in left.values() for item in same}
    for index, item in enumerate(items[:len(rows)]):
        if rows[index] is None and item.id in gone:
            rows[index] = item
            gone.remove(item.id)
    return rows, gone


def apply_checklist(db, task_id, checklist, items=()):
    # Reuse the projection read while holding the parent task lock.
    # Preserve the order of trigger-visible edits and scope all DML by task.
    table = ChecklistItem.__table__
    rows, gone = match_checklist(checklist, items)
    # New lines go to the end by themselves. Number the whole list only when lines moved or came in between.
    place = {item.id: index for index, item in enumerate(items)}
    order = [len(items) if row is None else place[row.id] for row in rows]
    moved = order != sorted(order)
    edits = []
    for index, ((title, done), row) in enumerate(zip(checklist, rows)):
        if row is None:
            db.add(ChecklistItem(task_id=task_id, title=title, done=done, **({"position": index + 1} if moved else {})))
        elif moved or (row.title, row.done) != (title, done):
            edits.append({"item_id": row.id, "new_title": title, "new_done": done, "new_position": index + 1})
    if edits:
        values = {"title": bindparam("new_title"), "done": bindparam("new_done")}
        if moved:
            values["position"] = bindparam("new_position")
        else:
            edits = [{key: value for key, value in edit.items() if key != "new_position"} for edit in edits]
        db.execute(update(table).where(table.c.task_id == task_id, table.c.id == bindparam("item_id")).values(values), edits)
    if gone:
        db.execute(delete(table).where(table.c.task_id == task_id, table.c.id.in_(gone)))
    db.flush()


def gate_error(db, task, status):
    """Why the API would refuse this status, or None. Its execution rules live in the API layer; load that only for
    a card they apply to, so this worker stays small."""
    ruled = or_(select(HermesExecution.id).where(HermesExecution.task_id == task.id).exists(),
                select(TaskWorkType.task_id).where(TaskWorkType.task_id == task.id).exists())
    if status != "verification" or not db.scalar(select(ruled)):
        return status_error(db, task, status)
    from fastapi import HTTPException
    from .core import validate_status
    try:
        validate_status(db, task, status)
    except HTTPException as exc:
        return exc.detail
    return None


def apply_to_task(db, task, merged, local, items):
    """Apply merged values to the task and return the state allowed by its gates."""
    if merged["title"] != local["title"]:
        task.title = merged["title"]
    if merged["description"] != local["description"]:
        task.description = merged["description"]
    if merged["checklist"] != local["checklist"]:
        apply_checklist(db, task.id, merged["checklist"], items)
    result = dict(merged)
    if merged["status"] != task.status:
        target = merged["status"]
        if target in CLOSED_STATUSES:
            # A person decides in ProjectBoard whether this is done or cancelled; what was decided there stays.
            target = task.status if task.status in CLOSED_STATUSES else "verification"
        if target != task.status and gate_error(db, task, target) is None:
            if task.status == "done":
                restart_verification(db, task.id)
            task.status, task.board_position = target, None
        result["status"] = task.status
        result["closed"] = desired_closed(task.status, merged["closed"])
    db.flush()
    return result


# ---------------------------------------------------------------- Gitea client

STATUS_LABELS = frozenset(LABEL_PREFIX + status for status in STATUSES)


class GiteaIssues:
    """Issue writes with a dedicated, issue-scoped credential on the configured instance."""

    def __init__(self, client=None):
        self.base = os.environ["GITEA_BASE_URL"].rstrip("/")
        parsed = urlsplit(self.base)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("GITEA_BASE_URL must be an HTTPS instance URL")
        self.token = os.environ["GITEA_ISSUE_TOKEN"]
        if not self.token:
            raise KeyError("GITEA_ISSUE_TOKEN")
        self._client = client
        self._login = None

    def wrote(self, row):
        """Whether this sync's own account wrote an issue or comment; None when that account is not known. The login
        comes from GITEA_ISSUE_BOT, or from Gitea when the token may read its own user."""
        if self._login is None:
            login = os.getenv("GITEA_ISSUE_BOT", "").strip().lower()
            if not login:
                try:
                    me = worker_json(self.client, "GET", self.base + "/api/v1/user", deadline=getattr(self, "deadline", None),
                                     timeout=15, headers={"Authorization": "token " + self.token})
                    login = str(me["login"]).lower()
                except (httpx.HTTPStatusError, ValueError, KeyError, TypeError):
                    log.warning("The issue bot's login is unknown: set GITEA_ISSUE_BOT")
            self._login = login
        if not self._login:
            return None
        user = row.get("user")
        return isinstance(user, dict) and str(user.get("login")).lower() == self._login

    @property
    def client(self):
        # Idle lease checks require credentials but no TLS client or trust store.
        if self._client is None:
            self._client = httpx.Client(timeout=15, follow_redirects=False, trust_env=False)
        return self._client

    def close(self):
        if self._client is not None:
            self._client.close()

    def _path(self, full_name, suffix=""):
        if time.monotonic() >= getattr(self, "deadline", float("inf")):
            raise TimeoutError("Issue request deadline")
        parts = full_name.split("/")
        if len(parts) != 2 or any(not part or part in {".", ".."} for part in parts):
            raise ValueError("Invalid repository name")
        return self.base + "/api/v1/repos/" + "/".join(quote(part, safe="") for part in parts) + suffix

    def call(self, method, full_name, suffix="", **kwargs):
        return worker_json(self.client, method, self._path(full_name, suffix), allow_empty=True,
                           deadline=getattr(self, "deadline", None), timeout=15, headers={"Authorization": "token " + self.token}, **kwargs)

    def issues(self, full_name, since, page):
        params = {"state": "all", "type": "issues", "page": page, "limit": PAGE_SIZE}
        if since is not None:
            params["since"] = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows = self.call("GET", full_name, "/issues", params=params)
        if not isinstance(rows, list):
            raise ValueError("Invalid provider response")
        return rows

    def issue(self, full_name, number):
        return self.call("GET", full_name, f"/issues/{int(number)}")

    def search_pages(self, full_name, path, **params):
        for page in range(1, MAX_PAGES + 1):
            rows = self.call("GET", full_name, path, params={**params, "page": page, "limit": PAGE_SIZE})
            if not isinstance(rows, list) or len(rows) > PAGE_SIZE:
                raise ValueError("Invalid marker page")
            yield from rows
            if len(rows) < PAGE_SIZE:
                return
            del rows
        raise ValueError("Incomplete marker search")

    def find_marker(self, full_name, task_id):
        for row in self.search_pages(full_name, "/issues", state="all", type="issues", q=str(task_id)):
            _, _, marker = parse_body(row.get("body"))
            if marker == task_id and not row.get("pull_request"):
                mine = self.wrote(row)
                if mine is None:
                    raise ValueError("Unknown issue bot")  # adopting or creating could both be wrong
                if mine:
                    return row
        return None

    def create(self, full_name, title, body, label_ids):
        return self.call("POST", full_name, "/issues", json={"title": title, "body": body, "labels": label_ids})

    def edit(self, full_name, number, fields):
        return self.call("PATCH", full_name, f"/issues/{int(number)}", json=fields)

    def labels(self, full_name):
        found = {}
        for page in range(1, 11):
            rows = self.call("GET", full_name, "/labels", params={"page": page, "limit": PAGE_SIZE}) or []
            if not isinstance(rows, list) or len(rows) > PAGE_SIZE:
                raise ValueError("Invalid labels")
            for row in rows:
                if isinstance(row, dict) and row.get("name") in STATUS_LABELS:
                    found[row["name"]] = row["id"]
            if len(rows) < PAGE_SIZE:
                break
        else:
            if len(found) != len(STATUS_LABELS):
                raise ValueError("Incomplete label search")
        return found

    def create_label(self, full_name, name, color):
        return self.call("POST", full_name, "/labels", json={"name": name, "color": color})["id"]

    def add_labels(self, full_name, number, label_ids):
        self.call("POST", full_name, f"/issues/{int(number)}/labels", json={"labels": label_ids})

    def remove_label(self, full_name, number, label_id):
        self.call("DELETE", full_name, f"/issues/{int(number)}/labels/{int(label_id)}")

    def repository_comments(self, full_name, since, page):
        params = {"page": page, "limit": PAGE_SIZE}
        if since is not None:
            params["since"] = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows = self.call("GET", full_name, "/issues/comments", params=params)
        if not isinstance(rows, list):
            raise ValueError("Invalid provider response")
        return rows

    def comments(self, full_name, number):
        return self.search_pages(full_name, f"/issues/{int(number)}/comments")

    def comment(self, full_name, number, body):
        return self.call("POST", full_name, f"/issues/{int(number)}/comments", json={"body": body})


def ensure_labels(gitea, full_name):
    labels = gitea.labels(full_name)
    ids = {}
    for status in STATUSES:
        name = LABEL_PREFIX + status
        ids[status] = labels[name] if name in labels else gitea.create_label(full_name, name, LABEL_COLORS[status])
    return ids


def issue_changes(issue, merged, task_id, key):
    """Compute provider writes without making network calls under a row lock."""
    fields = {}
    if (issue.get("title") or "")[:TITLE_LIMIT] != merged["title"]:
        fields["title"] = merged["title"]
    body = render_body(merged["description"], merged["checklist"], task_id, key)
    if normalize_text(issue.get("body")) != normalize_text(body):
        fields["body"] = body
    state = "closed" if merged["closed"] else "open"
    if issue.get("state") != state:
        fields["state"] = state
    current = set(issue_status_labels(issue))
    return fields, current - {merged["status"]}, merged["status"] not in current


def error_text(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        return f"Gitea request failed ({exc.response.status_code})"
    return f"Issue sync failed ({type(exc).__name__})"


# ---------------------------------------------------------------- the pass

class Pass:
    def __init__(self, factory, gitea, project_id, now):
        self.factory, self.gitea, self.project_id, self.now = factory, gitea, project_id, now
        with factory() as db:
            (self.repository_id, self.full_name, self.external_id, self.key,
             status, self.cursor, self.since, resume) = db.execute(
                select(Repository.id, Repository.full_name, Repository.external_id,
                       Project.key, Project.status, IssueSync.cursor, IssueSync.since, IssueSync.resume)
                .select_from(IssueSync)
                .join(Project, Project.id == IssueSync.project_id)
                .join(Repository, Repository.id == IssueSync.repository_id)
                .where(IssueSync.project_id == project_id)
            ).one()
            self.archived = status == "archived"
        self.resume = dict(resume or {})
        self.handled = set()
        self.labels = None
        self.deadline = time.monotonic() + LEASE.total_seconds() - 30
        self.errors = 0
        self.conflicted = set()

    def task_key(self, task):
        return f"{self.key}-{task.number:04d}"

    def stage_issue(self, db, task, link, issue, merged):
        link.retry_after = None
        fields, remove, add = issue_changes(issue, merged, task.id, self.task_key(task))
        if not (fields or remove or add):
            if link.snapshot != merged or link.state != "linked" or link.synced_at is None:
                link.snapshot, link.state, link.synced_at = merged, "linked", self.now
            return
        # Persist the retry marker before HTTP. Only advance the common
        # snapshot after all operations succeeded. Recovery re-reads Gitea.
        link.state = "error"
        db.info["issue_write"] = (task.id, issue["number"], fields, remove, add, merged)

    @contextmanager
    def issue_transaction(self):
        with self.factory() as db, db.begin():
            yield db
            pending = db.info.pop("issue_write", None)
        if not pending:
            return
        task_id, number, fields, remove, add, merged = pending
        self.check_deadline()
        if fields:
            self.gitea.edit(self.full_name, number, fields)
        for status in remove:
            self.check_deadline()
            self.gitea.remove_label(self.full_name, number, self.labels[status])
        if add:
            self.check_deadline()
            self.gitea.add_labels(self.full_name, number, [self.labels[merged["status"]]])
        with self.factory() as db, db.begin():
            owned = select(IssueSync.project_id).where(
                IssueSync.project_id == self.project_id, IssueSync.repository_id == self.repository_id,
                IssueSync.lease_until == self.now + LEASE).exists()
            db.execute(update(TaskIssueLink.__table__).where(
                TaskIssueLink.task_id == task_id, TaskIssueLink.repository_id == self.repository_id,
                TaskIssueLink.issue_number == number, TaskIssueLink.state == "error", owned
            ).values(snapshot=merged, state="linked", synced_at=self.now))

    def reconcile(self, db, task, link, issue):
        items = checklist_rows(db, task.id)
        local = task_state(db, task, link.snapshot, items=items)
        base = link.snapshot or local
        remote = issue_state(issue, base)
        merged, conflicts = merge(base, local, remote)
        merged = apply_to_task(db, task, merged, local, items)
        self.stage_issue(db, task, link, issue, merged)
        if conflicts:
            self.conflicted.add(task.id)
            link.last_error = "Conflict resolved in favour of ProjectBoard: " + ", ".join(conflicts)
            # Make the overwritten Gitea values visible to assistants and reviewers in the project journal.
            if db.bind.dialect.name == "postgresql":
                db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:pid,0))"), {"pid": str(self.project_id)})
            db.add(ContextChange(project_id=self.project_id, entity="issue_sync_conflict", operation="UPDATE",
                                 record={"task_id": str(task.id), "issue_number": link.issue_number, "fields": conflicts,
                                         "gitea": {field: remote[field] for field in conflicts}}))
        elif task.id not in self.conflicted:
            link.last_error = None

    def inbound(self, issue, mine=None):
        """Merge one changed issue. `mine` tells whether this sync wrote an unlinked issue that carries a task marker."""
        if issue.get("pull_request") or not isinstance(issue.get("number"), int):
            return
        _, _, marker = parse_body(issue.get("body"))
        with self.issue_transaction() as db:
            link = db.scalar(select(TaskIssueLink).where(TaskIssueLink.repository_id == self.repository_id,
                                                         TaskIssueLink.issue_number == issue["number"]))
            if link is not None:
                task = db.scalar(select(Task).where(Task.id == link.task_id).with_for_update())
                if task is not None and task.project_id == self.project_id:
                    self.reconcile(db, task, link, issue)
                    return task.id
                return
            unknown_author = marker is not None and mine is None
            if not unknown_author:
                return self.adopt_or_import(db, issue, marker if mine else None)
        # Rare: ask Gitea who we are without holding the transaction, then look again.
        mine = self.gitea.wrote(issue)
        return None if mine is None else self.inbound(issue, mine)

    def adopt_or_import(self, db, issue, marker):
        if marker is not None:
            # An issue this sync created: adopt it if its task still waits for one, never import it twice.
            task = db.scalar(select(Task).where(Task.id == marker, Task.project_id == self.project_id).with_for_update())
            link = db.get(TaskIssueLink, marker) if task is not None else None
            if task is not None and (link is None or (link.state == "creating" and link.repository_id == self.repository_id)):
                if link is None:
                    link = TaskIssueLink(task_id=task.id, repository_id=self.repository_id)
                    db.add(link)
                link.issue_number = issue["number"]
                db.flush()
                self.reconcile(db, task, link, issue)
                return task.id
            return
        if issue.get("state") != "open":
            return
        import_key = f"gitea:{self.external_id}#{issue['number']}"
        if db.scalar(select(Task.id).where(Task.project_id == self.project_id, Task.import_key == import_key)) is not None:
            return
        project = db.scalar(select(Project).where(Project.id == self.project_id).with_for_update())
        remote = issue_state(issue)
        status = remote["status"] if remote["status"] in OPEN_STATUSES else "inbox"
        task = Task(project_id=project.id, number=project.next_task_number, import_key=import_key,
                    title=remote["title"] or f"Issue {issue['number']}", description=remote["description"], status=status)
        project.next_task_number += 1
        db.add(task)
        db.flush()
        apply_checklist(db, task.id, remote["checklist"])
        snapshot = task_state(db, task, remote)
        link = TaskIssueLink(task_id=task.id, repository_id=self.repository_id, issue_number=issue["number"], state="linked")
        db.add(link)
        db.flush()
        self.stage_issue(db, task, link, issue, snapshot)
        return task.id

    def create_issue(self, task_id):
        with self.factory() as db, db.begin():
            task = db.scalar(select(Task).where(Task.id == task_id, Task.project_id == self.project_id).with_for_update())
            link = db.get(TaskIssueLink, task_id)
            if task is None or (link is not None and (link.repository_id != self.repository_id or link.issue_number is not None)):
                return
            if link is None:
                if task.status in CLOSED_STATUSES:
                    return
                # Reserve the link first so a crash after the provider call is recovered by its marker.
                db.add(TaskIssueLink(task_id=task.id, repository_id=self.repository_id, state="creating"))
                fresh = True
            else:
                fresh = False
        issue = None if fresh else self.gitea.find_marker(self.full_name, task_id)
        if issue is None:
            with self.factory() as db, db.begin():
                task = db.scalar(select(Task).where(Task.id == task_id, Task.project_id == self.project_id)
                                 .with_for_update())
                link = db.get(TaskIssueLink, task_id)
                if (task is None or link is None or link.repository_id != self.repository_id
                        or link.issue_number is not None):
                    return
                initial = task_state(db, task)
                link.snapshot = initial
                key = self.task_key(task)
            self.check_deadline()
            body = render_body(initial["description"], initial["checklist"], task_id, key)
            issue = self.gitea.create(self.full_name, initial["title"], body, [self.labels[initial["status"]]])
        with self.issue_transaction() as db:
            task = db.scalar(select(Task).where(Task.id == task_id, Task.project_id == self.project_id).with_for_update())
            link = db.get(TaskIssueLink, task_id)
            if task is None or link is None or link.repository_id != self.repository_id or link.issue_number is not None:
                return
            link.issue_number = issue["number"]
            db.flush()
            self.reconcile(db, task, link, issue)

    def outbound(self, task_id):
        with self.factory() as db:
            link = db.execute(select(TaskIssueLink.repository_id, TaskIssueLink.issue_number)
                              .where(TaskIssueLink.task_id == task_id)).one_or_none()
            number = link.issue_number if link is not None and link.repository_id == self.repository_id else None
            pending = link is not None and link.repository_id == self.repository_id and number is None
        if link is None or pending:
            return self.create_issue(task_id)
        if number is None:
            return
        try:
            issue = self.gitea.issue(self.full_name, number)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (404, 410):
                raise
            with self.factory() as db, db.begin():
                # A fresh journal entry bypasses this retry-only delay.
                owner = db.scalar(select(IssueSync.project_id).where(
                    IssueSync.project_id == self.project_id, IssueSync.repository_id == self.repository_id,
                    IssueSync.lease_until == self.now + LEASE).with_for_update())
                if owner is None:
                    raise TimeoutError("Issue lease replaced")
                db.execute(update(TaskIssueLink.__table__).where(
                    TaskIssueLink.task_id == task_id, TaskIssueLink.repository_id == self.repository_id,
                    TaskIssueLink.issue_number == number).values(
                        state="error", last_error="Issue no longer exists in Gitea",
                        retry_after=self.now + timedelta(minutes=15)))
            return
        with self.issue_transaction() as db:
            task = db.scalar(select(Task).where(Task.id == task_id, Task.project_id == self.project_id).with_for_update())
            link = db.get(TaskIssueLink, task_id)
            if task is not None and link is not None and link.repository_id == self.repository_id and link.issue_number == number:
                self.reconcile(db, task, link, issue)

    def lock_comment(self, db, cid, number, state):
        self.check_deadline()
        return db.scalar(select(TaskComment)
            .join(TaskIssueLink, TaskIssueLink.task_id == TaskComment.task_id)
            .join(Task, Task.id == TaskComment.task_id)
            .join(IssueSync, IssueSync.project_id == Task.project_id)
            .where(TaskComment.id == cid, TaskComment.issue_state == state,
                   TaskIssueLink.issue_number == number, TaskIssueLink.repository_id == self.repository_id,
                   Task.project_id == self.project_id, IssueSync.repository_id == self.repository_id,
                   IssueSync.lease_until == self.now + LEASE)
            .with_for_update(of=(TaskComment, TaskIssueLink, IssueSync)))

    def comments(self):
        with self.factory() as db:
            rows = db.execute(select(TaskComment.id, TaskIssueLink.issue_number, TaskComment.issue_state)
                              .join(TaskIssueLink, TaskIssueLink.task_id == TaskComment.task_id)
                              .join(Task, Task.id == TaskComment.task_id)
                              .where(Task.project_id == self.project_id, TaskIssueLink.repository_id == self.repository_id,
                                     TaskIssueLink.issue_number.is_not(None), TaskComment.issue_state.in_(["pending", "posting"]))
                              .order_by(TaskComment.created_at, TaskComment.id).limit(100)).all()
        # Read each ambiguous thread only once, retaining only requested IDs.
        retries = {}
        for cid, number, state in rows:
            if state == "posting":
                retries.setdefault(number, set()).add(COMMENT_MARKER.format(cid))
        recovered = {}
        for comment_id, number, expected_state in rows:
            self.check_deadline()
            try:
                with self.factory() as db, db.begin():
                    comment = self.lock_comment(db, comment_id, number, expected_state)
                    if comment is None:
                        continue
                    retry = expected_state == "posting"
                    comment.issue_state = "posting"
                    author, body = comment.author_kind, comment.body
                marker = COMMENT_MARKER.format(comment_id)
                posted = None
                if retry:
                    if number not in recovered:
                        recovered[number] = None  # incomplete search must never authorize a POST
                        wanted = retries[number]
                        found = {}
                        for row in self.gitea.comments(self.full_name, number):
                            self.check_deadline()
                            text_body = row.get("body") or ""
                            tags = COMMENT_TAG.finditer(text_body)
                            for match in tags if self.gitea.wrote(row) is not False else ():
                                tag = match.group()
                                if tag in wanted:
                                    found[tag] = {"id": row.get("id")}
                                    wanted.remove(tag)
                            if not wanted:
                                break
                        recovered[number] = found
                    if recovered[number] is None:
                        raise ValueError("Incomplete recovery")
                    posted = recovered[number].get(marker)
                if posted is None:
                    self.check_deadline()
                    if retry:
                        with self.factory() as db, db.begin():
                            if self.lock_comment(db, comment_id, number, "posting") is None:
                                continue
                    label = "an agent" if author == "agent" else "a member"
                    posted = self.gitea.comment(self.full_name, number, f"{body}\n\n{marker} Comment from {label} in ProjectBoard")
                if not isinstance(posted, dict) or type(posted.get("id")) is not int or posted["id"] <= 0:
                    raise ValueError("Missing provider comment ID")
                with self.factory() as db, db.begin():
                    comment = self.lock_comment(db, comment_id, number, "posting")
                    if comment is not None:
                        comment.issue_state = "posted"
                        comment.issue_comment_id = posted["id"]
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                self.errors += 1
                log.warning("Issue comment %s failed (%s)", comment_id, error_text(exc))

    def inbound_comment(self, row):
        """Copy a comment written in Gitea onto the linked task; comments posted by this sync are skipped."""
        body, comment_id = row.get("body") or "", row.get("id")
        match = ISSUE_URL.search(row.get("issue_url") or "")
        if match is None or not isinstance(comment_id, int):
            return
        if "<!-- projectboard:comment " in body and self.gitea.wrote(row) is not False:
            return
        with self.factory() as db, db.begin():
            # Provider IDs are globally unique in the schema. A reused ID must
            # never redirect an edit to another issue, repository or project.
            match_row = db.execute(
                select(TaskIssueLink.task_id, TaskComment)
                .select_from(TaskIssueLink)
                .join(Task, Task.id == TaskIssueLink.task_id)
                .outerjoin(TaskComment, TaskComment.issue_comment_id == comment_id)
                .where(TaskIssueLink.repository_id == self.repository_id,
                       TaskIssueLink.issue_number == int(match.group(1)), Task.project_id == self.project_id)
            ).one_or_none()
            if match_row is None:
                return
            task_id, existing = match_row
            if existing is not None:
                if existing.task_id == task_id and existing.author_kind == "gitea" and existing.body != body[:10000]:
                    existing.body = body[:10000]
                return
            if not body.strip():
                return
            user = row.get("user")
            login = user.get("login") if isinstance(user, dict) and isinstance(user.get("login"), str) else None
            try:
                created = datetime.fromisoformat(str(row.get("created_at")).replace("Z", "+00:00"))
            except ValueError:
                created = self.now
            db.add(TaskComment(task_id=task_id, author_kind="gitea", author_name=(login or "")[:100] or None,
                               body=body[:10000], created_at=created, issue_state="posted", issue_comment_id=comment_id))

    def candidate_query(self, upto, sqlite=False):
        if self.cursor is None:
            # Initial pass: every open task without an issue receives one.
            ids = select(Task.id.label("candidate_id")).where(
                Task.project_id == self.project_id, Task.status.not_in(CLOSED_STATUSES),
                Task.id.not_in(select(TaskIssueLink.task_id)))
        else:
            field = case((ContextChange.entity == "task", ContextChange.record["id"].as_string()),
                         else_=ContextChange.record["task_id"].as_string())
            value = func.nullif(field, "")
            # PostgreSQL orders native UUIDs. SQLite stores lowercase hex.
            ident = (type_coerce(func.lower(func.replace(value, "-", "")), Task.id.type)
                     if sqlite else cast(value, Task.id.type))
            ids = select(ident.label("candidate_id")).where(
                ContextChange.project_id == self.project_id, ContextChange.seq > self.cursor,
                ContextChange.seq <= upto, ContextChange.entity.in_(["task", "checklist_item"]))
        retries = select(TaskIssueLink.task_id).join(Task, Task.id == TaskIssueLink.task_id).where(
            Task.project_id == self.project_id, TaskIssueLink.repository_id == self.repository_id,
            or_(TaskIssueLink.state == "creating",
                (TaskIssueLink.state == "error") & or_(TaskIssueLink.retry_after.is_(None),
                                                       TaskIssueLink.retry_after <= self.now)))
        return ids.union(retries).order_by("candidate_id").execution_options(yield_per=256)

    def changed_tasks(self, upto):
        # Freeze the retry set before outbound writes. Spill only binary UUIDs
        # on large passes and release the database before the first HTTP call.
        with SpooledTemporaryFile(max_size=256 * 1024, mode="w+b") as packed:
            with self.factory() as db:
                query = self.candidate_query(upto, sqlite=db.get_bind().dialect.name == "sqlite")
                for value in db.scalars(query):
                    if value is not None:
                        packed.write(value.bytes)
            packed.seek(0)
            while chunk := packed.read(16 * 256):
                for offset in range(0, len(chunk), 16):
                    yield UUID(bytes=chunk[offset:offset + 16])

    def check_deadline(self):
        if time.monotonic() >= self.deadline:
            raise TimeoutError("Issue lease deadline")

    def checkpoint(self):
        # Only a successfully consumed prefix is durable. Never advance the
        # journal cutoff or the since window before outbound work commits.
        if "anchor" not in self.resume:
            return
        with self.factory.begin() as db:
            if db.execute(update(IssueSync.__table__).where(
                    IssueSync.project_id == self.project_id, IssueSync.repository_id == self.repository_id,
                    IssueSync.lease_until == self.now + LEASE).values(resume=self.resume)).rowcount != 1:
                raise TimeoutError("Issue lease replaced")

    def unchanged_comments(self, rows):
        # Only skip exact matches on this project and binding. All inserts,
        # edits, conflicts and ambiguous IDs retain the normal write checks.
        ids = [row["id"] for row in rows if isinstance(row, dict)
               and type(row.get("id")) is int and 0 < row["id"] < 2**63]
        if not ids:
            return {}
        with self.factory() as db:
            return {(cid, number): body for cid, number, body in db.execute(
                select(TaskComment.issue_comment_id, TaskIssueLink.issue_number, TaskComment.body)
                .join(TaskIssueLink, TaskIssueLink.task_id == TaskComment.task_id)
                .join(Task, Task.id == TaskComment.task_id)
                .where(Task.project_id == self.project_id,
                       TaskIssueLink.repository_id == self.repository_id,
                       TaskComment.author_kind == "gitea", TaskComment.issue_comment_id.in_(ids)))}

    def read_pages(self, fetch, consume, key):
        complete = True
        failures = (ValueError, KeyError, TypeError)
        if key == "number":
            failures += (httpx.HTTPError,)
        first = self.resume.get(key, 1)
        first = first or 1
        if first > 1:
            # Offsets are hints only. Restart if the page boundary moved.
            prior = fetch(self.full_name, self.since, first - 1)
            if len(prior) != PAGE_SIZE or prior[-1].get(key) != self.resume.get(key + "_last"):
                first = 1
            del prior
        for page in range(first, first + MAX_PAGES):
            self.check_deadline()
            rows = fetch(self.full_name, self.since, page)
            if len(rows) > PAGE_SIZE:
                raise ValueError("Invalid issue page size")
            known = self.unchanged_comments(rows) if key == "id" and consume == self.inbound_comment else {}
            for row in rows:
                try:
                    self.check_deadline()
                    if known and isinstance(row, dict) and type(row.get("id")) is int:
                        match = ISSUE_URL.search(row.get("issue_url") or "")
                        if match and known.get((row["id"], int(match.group(1)))) == (row.get("body") or "")[:10000]:
                            continue
                    reconciled = consume(row)
                    if key == "number" and reconciled is not None:
                        self.handled.add(reconciled)
                except failures as exc:
                    self.errors += 1
                    complete = False
                    log.warning("Issue sync failed (%s, %s)", key, error_text(exc))
            if len(rows) < PAGE_SIZE:
                if complete:
                    self.resume[key] = 0
                    self.resume.pop(key + "_last", None)
                return complete
            if complete and isinstance(rows[-1].get(key), int):
                self.resume[key] = page + 1
                self.resume[key + "_last"] = rows[-1][key]
                self.checkpoint()
            # A full page always has a last row. Release both references
            # before reading the next HTTP response.
            del row, rows, known
        return False

    def run(self):
        if self.archived:
            return
        started = self.now
        self.labels = ensure_labels(self.gitea, self.full_name)
        anchor = datetime.fromisoformat(self.resume.setdefault("anchor", started.isoformat()))
        with self.factory() as db:
            upto = db.scalar(select(func.max(ContextChange.seq)).where(ContextChange.project_id == self.project_id)) or 0
        issues_complete = self.resume.get("number") == 0 or self.read_pages(self.gitea.issues, self.inbound, "number")
        comments_complete = self.resume.get("id") == 0 or self.read_pages(self.gitea.repository_comments, self.inbound_comment, "id")
        complete = issues_complete and comments_complete
        for task_id in self.changed_tasks(upto):
            self.check_deadline()
            if task_id in self.handled:
                continue  # locked inbound merge covered the pre-fetch journal cutoff
            try:
                self.outbound(task_id)
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                self.errors += 1
                log.warning("Task %s issue sync failed (%s)", task_id, error_text(exc))
                with self.factory() as db, db.begin():
                    link = db.get(TaskIssueLink, task_id)
                    if link is not None and link.repository_id == self.repository_id:
                        link.state, link.last_error = ("creating" if link.issue_number is None else "error"), error_text(exc)
        self.comments()
        with self.factory() as db, db.begin():
            sync = db.scalar(select(IssueSync).where(
                IssueSync.project_id == self.project_id, IssueSync.repository_id == self.repository_id,
                IssueSync.lease_until == started + LEASE).with_for_update())
            if sync is None:
                return
            sync.cursor = upto
            sync.resume = None if complete else self.resume
            if complete:
                # Overlap the window: Gitea filters on updated_at with second precision.
                sync.since = anchor - timedelta(minutes=1)
            sync.synced_at = started
            sync.last_error = None if not self.errors else f"{self.errors} item(s) failed; retried on the next pass"


# Claim and return the key in one statement. Keep the candidate independent
# of the outer UPDATE so the database evaluates the locked selection once.
_ISSUE_DUE = (
    select(IssueSync.project_id).join(Repository, Repository.id == IssueSync.repository_id)
    .where(Repository.provider == "gitea", Repository.instance == bindparam("provider_base"),
           or_(IssueSync.sync_after.is_(None), IssueSync.sync_after <= bindparam("due_at")),
           or_(IssueSync.lease_until.is_(None), IssueSync.lease_until <= bindparam("due_at")))
    .order_by(IssueSync.sync_after.asc().nulls_first(), IssueSync.project_id)
    .limit(1).with_for_update(of=IssueSync, skip_locked=True).correlate(None)
)
ISSUE_CLAIM = (
    update(IssueSync.__table__).where(IssueSync.project_id == _ISSUE_DUE.scalar_subquery())
    .values(lease_until=bindparam("lease_end"), sync_after=bindparam("next_poll"))
    .returning(IssueSync.project_id)
)


def claim(factory, base, now, interval):
    with factory() as db, db.begin():
        return db.execute(ISSUE_CLAIM, {"provider_base": base, "due_at": now,
                                       "lease_end": now + LEASE, "next_poll": now + interval}).scalar_one_or_none()


def sync_once(*, now=None, interval=None, gitea=None, factory=None):
    """Run one project's issue pass. Returns False when nothing was due or sync is not configured."""
    factory = factory or session_factory()
    try:
        client = gitea or GiteaIssues()
    except (KeyError, ValueError):
        return False
    interval = interval or timedelta(seconds=max(30, int(os.getenv("GITEA_ISSUE_SYNC_INTERVAL", "60"))))
    deadline = time.monotonic() + LEASE.total_seconds() - 30
    started = now or datetime.now(timezone.utc)
    try:
        project_id = claim(factory, client.base, started, interval)
        if project_id is None:
            return False
        owned = (IssueSync.project_id == project_id, IssueSync.lease_until == started + LEASE)
        release = {"lease_until": None}
        try:
            work = Pass(factory, client, project_id, started)
            work.deadline = min(work.deadline, deadline)
            if isinstance(client, GiteaIssues):
                client.deadline = work.deadline
            work.run()
        except (httpx.HTTPError, ValueError, KeyError, TypeError, TimeoutError) as exc:
            log.warning("Issue sync for project %s failed (%s)", project_id, error_text(exc))
            release["last_error"] = error_text(exc)
        finally:
            with factory() as db, db.begin():
                db.execute(update(IssueSync.__table__).where(*owned).values(**release))
        return True
    finally:
        if gitea is None:
            client.close()


def mark_due(db, repository_ids, now=None):
    """Make issue sync for these repositories due immediately (webhook hint, payload not trusted)."""
    if not repository_ids:
        return
    due = now or datetime.now(timezone.utc)
    return db.execute(update(IssueSync).where(IssueSync.repository_id.in_(repository_ids),
                                       IssueSync.sync_after > due).values(sync_after=due)).rowcount
