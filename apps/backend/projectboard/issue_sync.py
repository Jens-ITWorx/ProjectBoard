"""Two-way synchronization between ProjectBoard tasks and Gitea issues.

Each linked task keeps a snapshot of the state both sides last agreed on. A pass compares the
task (local) and the issue (remote) with that snapshot field by field: a side that differs from
the snapshot changed, the other side receives the change, and the snapshot moves to the merged
state. A write therefore never comes back as a change (no echo loop). When both sides changed the
same field, ProjectBoard wins and the conflict is recorded.

ProjectBoard's completion gates still apply to changes from Gitea. Closing an issue completes the
task only when its criteria, checklist and subtasks allow it; otherwise the task moves to
Verification and the issue stays closed.
"""
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlsplit
from uuid import UUID

import httpx
from fastapi import HTTPException
from sqlalchemy import func, or_, select, text

from .context_changes import ContextChange
from .core import ensure_task_status
from .core_models import Project, Task
from .database import session_factory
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


def task_state(db, task, base=None):
    items = db.scalars(select(ChecklistItem).where(ChecklistItem.task_id == task.id).order_by(ChecklistItem.id))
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

def apply_checklist(db, task_id, checklist):
    items = list(db.scalars(select(ChecklistItem).where(ChecklistItem.task_id == task_id).order_by(ChecklistItem.id)))
    for index, (title, done) in enumerate(checklist):
        if index < len(items):
            if items[index].title != title or items[index].done != done:
                items[index].title, items[index].done = title, done
        else:
            db.add(ChecklistItem(task_id=task_id, title=title, done=done))
    for item in items[len(checklist):]:
        db.delete(item)
    db.flush()


def apply_to_task(db, task, merged, local):
    """Apply merged values to the task; return the merged state adjusted to what the gates allowed."""
    if merged["title"] != local["title"]:
        task.title = merged["title"]
    if merged["description"] != local["description"]:
        task.description = merged["description"]
    if merged["checklist"] != local["checklist"]:
        apply_checklist(db, task.id, merged["checklist"])
    result = dict(merged)
    if merged["status"] != task.status:
        candidates = [merged["status"]] + (["verification"] if merged["status"] == "done" and task.status != "verification" else [])
        applied = None
        for status in candidates:
            try:
                ensure_task_status(db, task, status)
            except HTTPException:
                continue
            applied = status
            break
        if applied is not None:
            task.status, task.board_position = applied, None
        result["status"] = task.status
        result["closed"] = desired_closed(task.status, merged["closed"])
    db.flush()
    return result


# ---------------------------------------------------------------- Gitea client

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
        self.client = client or httpx.Client(timeout=15, follow_redirects=False, trust_env=False)

    def close(self):
        self.client.close()

    def _path(self, full_name, suffix=""):
        parts = full_name.split("/")
        if len(parts) != 2 or any(not part or part in {".", ".."} for part in parts):
            raise ValueError("Invalid repository name")
        return self.base + "/api/v1/repos/" + "/".join(quote(part, safe="") for part in parts) + suffix

    def call(self, method, full_name, suffix="", **kwargs):
        response = self.client.request(method, self._path(full_name, suffix), headers={"Authorization": "token " + self.token}, **kwargs)
        response.raise_for_status()
        return response.json() if response.content else None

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

    def find_marker(self, full_name, task_id):
        rows = self.call("GET", full_name, "/issues", params={"state": "all", "type": "issues", "q": str(task_id), "limit": PAGE_SIZE})
        for row in rows or []:
            _, _, marker = parse_body(row.get("body"))
            if marker == task_id and not row.get("pull_request"):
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
            found.update({row["name"]: row["id"] for row in rows if isinstance(row, dict)})
            if len(rows) < PAGE_SIZE:
                break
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
        return self.call("GET", full_name, f"/issues/{int(number)}/comments") or []

    def comment(self, full_name, number, body):
        return self.call("POST", full_name, f"/issues/{int(number)}/comments", json={"body": body})


def ensure_labels(gitea, full_name):
    labels = gitea.labels(full_name)
    ids = {}
    for status in STATUSES:
        name = LABEL_PREFIX + status
        ids[status] = labels[name] if name in labels else gitea.create_label(full_name, name, LABEL_COLORS[status])
    return ids


def push_issue(gitea, full_name, issue, merged, task_id, key, label_ids):
    """Bring the issue to the merged state with the fewest writes; return the resulting issue view."""
    fields = {}
    if (issue.get("title") or "")[:TITLE_LIMIT] != merged["title"]:
        fields["title"] = merged["title"]
    body = render_body(merged["description"], merged["checklist"], task_id, key)
    if normalize_text(issue.get("body")) != normalize_text(body):
        fields["body"] = body
    state = "closed" if merged["closed"] else "open"
    if issue.get("state") != state:
        fields["state"] = state
    if fields:
        gitea.edit(full_name, issue["number"], fields)
    current = set(issue_status_labels(issue))
    for status in current - {merged["status"]}:
        gitea.remove_label(full_name, issue["number"], label_ids[status])
    if merged["status"] not in current:
        gitea.add_labels(full_name, issue["number"], [label_ids[merged["status"]]])


def error_text(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        return f"Gitea request failed ({exc.response.status_code})"
    return f"Issue sync failed ({type(exc).__name__})"


# ---------------------------------------------------------------- the pass

class Pass:
    def __init__(self, factory, gitea, project_id, now):
        self.factory, self.gitea, self.project_id, self.now = factory, gitea, project_id, now
        with factory() as db:
            sync = db.get(IssueSync, project_id)
            project = db.get(Project, project_id)
            repository = db.get(Repository, sync.repository_id)
            self.repository_id, self.full_name = repository.id, repository.full_name
            self.external_id, self.key = repository.external_id, project.key
            self.archived = project.status == "archived"
            self.cursor, self.since = sync.cursor, sync.since
        self.labels = None
        self.errors = 0
        self.conflicted = set()

    def task_key(self, task):
        return f"{self.key}-{task.number:04d}"

    def reconcile(self, db, task, link, issue):
        base = link.snapshot or task_state(db, task)
        local = task_state(db, task, base)
        remote = issue_state(issue, base)
        merged, conflicts = merge(base, local, remote)
        merged = apply_to_task(db, task, merged, local)
        push_issue(self.gitea, self.full_name, issue, merged, task.id, self.task_key(task), self.labels)
        link.snapshot, link.state, link.synced_at = merged, "linked", self.now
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

    def inbound(self, issue):
        if issue.get("pull_request") or not isinstance(issue.get("number"), int):
            return
        with self.factory() as db, db.begin():
            link = db.scalar(select(TaskIssueLink).where(TaskIssueLink.repository_id == self.repository_id,
                                                         TaskIssueLink.issue_number == issue["number"]))
            if link is not None:
                task = db.scalar(select(Task).where(Task.id == link.task_id).with_for_update())
                if task is not None and task.project_id == self.project_id:
                    self.reconcile(db, task, link, issue)
                return
            _, _, marker = parse_body(issue.get("body"))
            if marker is not None:
                # An issue this sync created: adopt it if its task still waits for one, never import it twice.
                task = db.scalar(select(Task).where(Task.id == marker, Task.project_id == self.project_id).with_for_update())
                link = db.get(TaskIssueLink, marker) if task is not None else None
                if task is not None and (link is None or (link.state == "creating" and link.repository_id == self.repository_id)):
                    if link is None:
                        link = TaskIssueLink(task_id=task.id, repository_id=self.repository_id)
                        db.add(link)
                    link.issue_number, link.snapshot = issue["number"], None
                    db.flush()
                    self.reconcile(db, task, link, issue)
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
            push_issue(self.gitea, self.full_name, issue, snapshot, task.id, self.task_key(task), self.labels)
            link.snapshot, link.synced_at = snapshot, self.now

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
        with self.factory() as db, db.begin():
            task = db.scalar(select(Task).where(Task.id == task_id).with_for_update())
            link = db.get(TaskIssueLink, task_id)
            if task is None or link is None or link.issue_number is not None:
                return
            local = task_state(db, task)
            if issue is None:
                body = render_body(local["description"], local["checklist"], task.id, self.task_key(task))
                issue = self.gitea.create(self.full_name, local["title"], body, [self.labels[local["status"]]])
            link.issue_number = issue["number"]
            db.flush()
            self.reconcile(db, task, link, issue)

    def outbound(self, task_id):
        with self.factory() as db:
            link = db.get(TaskIssueLink, task_id)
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
                link = db.get(TaskIssueLink, task_id)
                link.state, link.last_error = "error", "Issue no longer exists in Gitea"
            return
        with self.factory() as db, db.begin():
            task = db.scalar(select(Task).where(Task.id == task_id).with_for_update())
            link = db.get(TaskIssueLink, task_id)
            if task is not None and link is not None and link.issue_number == number:
                self.reconcile(db, task, link, issue)

    def comments(self):
        with self.factory() as db:
            rows = db.execute(select(TaskComment.id, TaskIssueLink.issue_number)
                              .join(TaskIssueLink, TaskIssueLink.task_id == TaskComment.task_id)
                              .join(Task, Task.id == TaskComment.task_id)
                              .where(Task.project_id == self.project_id, TaskIssueLink.repository_id == self.repository_id,
                                     TaskIssueLink.issue_number.is_not(None), TaskComment.issue_state.in_(["pending", "posting"]))
                              .order_by(TaskComment.created_at, TaskComment.id).limit(100)).all()
        for comment_id, number in rows:
            try:
                with self.factory() as db, db.begin():
                    comment = db.get(TaskComment, comment_id)
                    retry = comment.issue_state == "posting"
                    comment.issue_state = "posting"
                    author, body = comment.author_kind, comment.body
                marker = COMMENT_MARKER.format(comment_id)
                posted = None
                if retry:
                    posted = next((row for row in self.gitea.comments(self.full_name, number) if marker in (row.get("body") or "")), None)
                if posted is None:
                    label = "an agent" if author == "agent" else "a member"
                    posted = self.gitea.comment(self.full_name, number, f"{body}\n\n{marker} Comment from {label} in ProjectBoard")
                with self.factory() as db, db.begin():
                    comment = db.get(TaskComment, comment_id)
                    comment.issue_state = "posted"
                    if isinstance((posted or {}).get("id"), int):
                        comment.issue_comment_id = posted["id"]
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                self.errors += 1
                log.warning("Issue comment %s failed (%s)", comment_id, error_text(exc))

    def inbound_comment(self, row):
        """Copy a comment written in Gitea onto the linked task; comments posted by this sync are skipped."""
        body, comment_id = row.get("body") or "", row.get("id")
        match = ISSUE_URL.search(row.get("issue_url") or "")
        if match is None or not isinstance(comment_id, int) or "<!-- projectboard:comment " in body:
            return
        with self.factory() as db, db.begin():
            existing = db.scalar(select(TaskComment).where(TaskComment.issue_comment_id == comment_id))
            if existing is not None:
                if existing.author_kind == "gitea" and existing.body != body[:10000]:
                    existing.body = body[:10000]  # Edited in Gitea.
                return
            link = db.scalar(select(TaskIssueLink).join(Task, Task.id == TaskIssueLink.task_id).where(
                TaskIssueLink.repository_id == self.repository_id, TaskIssueLink.issue_number == int(match.group(1)),
                Task.project_id == self.project_id))
            if link is None or not body.strip():
                return
            user = row.get("user")
            login = user.get("login") if isinstance(user, dict) and isinstance(user.get("login"), str) else None
            try:
                created = datetime.fromisoformat(str(row.get("created_at")).replace("Z", "+00:00"))
            except ValueError:
                created = self.now
            db.add(TaskComment(task_id=link.task_id, author_kind="gitea", author_name=(login or "")[:100] or None,
                               body=body[:10000], created_at=created, issue_state="posted", issue_comment_id=comment_id))

    def changed_tasks(self, upto):
        changed = set()
        with self.factory() as db:
            if self.cursor is None:
                # Initial pass: every open task without an issue receives one.
                linked = select(TaskIssueLink.task_id)
                changed.update(db.scalars(select(Task.id).where(Task.project_id == self.project_id,
                                                                Task.status.not_in(CLOSED_STATUSES), Task.id.not_in(linked))))
            else:
                rows = db.execute(select(ContextChange.entity, ContextChange.record).where(
                    ContextChange.project_id == self.project_id, ContextChange.seq > self.cursor, ContextChange.seq <= upto,
                    ContextChange.entity.in_(["task", "checklist_item"]))).all()
                for entity, record in rows:
                    value = (record or {}).get("id" if entity == "task" else "task_id")
                    if value:
                        changed.add(UUID(str(value)))
            changed.update(db.scalars(select(TaskIssueLink.task_id).join(Task, Task.id == TaskIssueLink.task_id).where(
                Task.project_id == self.project_id, TaskIssueLink.repository_id == self.repository_id,
                TaskIssueLink.state.in_(["creating", "error"]))))
        return changed

    def run(self):
        if self.archived:
            return
        started = self.now
        self.labels = ensure_labels(self.gitea, self.full_name)
        with self.factory() as db:
            upto = db.scalar(select(func.max(ContextChange.seq)).where(ContextChange.project_id == self.project_id)) or 0
        complete = True
        for page in range(1, MAX_PAGES + 1):
            rows = self.gitea.issues(self.full_name, self.since, page)
            for issue in rows:
                try:
                    self.inbound(issue)
                except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                    self.errors += 1
                    complete = False
                    log.warning("Issue %s sync failed (%s)", issue.get("number"), error_text(exc))
            if len(rows) < PAGE_SIZE:
                break
        else:
            complete = False
        for page in range(1, MAX_PAGES + 1):
            rows = self.gitea.repository_comments(self.full_name, self.since, page)
            for row in rows:
                try:
                    self.inbound_comment(row)
                except (ValueError, KeyError, TypeError) as exc:
                    self.errors += 1
                    complete = False
                    log.warning("Issue comment %s sync failed (%s)", row.get("id"), error_text(exc))
            if len(rows) < PAGE_SIZE:
                break
        else:
            complete = False
        for task_id in sorted(self.changed_tasks(upto), key=str):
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
            sync = db.get(IssueSync, self.project_id)
            if sync is None or sync.repository_id != self.repository_id:
                return
            sync.cursor = upto
            if complete:
                # Overlap the window: Gitea filters on updated_at with second precision.
                sync.since = started - timedelta(minutes=1)
            sync.synced_at = started
            sync.last_error = None if not self.errors else f"{self.errors} item(s) failed; retried on the next pass"


def claim(factory, base, now, interval):
    with factory() as db, db.begin():
        sync = db.scalar(select(IssueSync).join(Repository, Repository.id == IssueSync.repository_id).where(
            Repository.provider == "gitea", Repository.instance == base,
            or_(IssueSync.sync_after.is_(None), IssueSync.sync_after <= now),
            or_(IssueSync.lease_until.is_(None), IssueSync.lease_until <= now),
        ).order_by(IssueSync.sync_after.asc().nulls_first(), IssueSync.project_id).with_for_update(of=IssueSync, skip_locked=True).limit(1))
        if sync is None:
            return None
        sync.lease_until, sync.sync_after = now + LEASE, now + interval
        return sync.project_id


def sync_once(*, now=None, interval=None, gitea=None, factory=None):
    """Run one project's issue pass. Returns False when nothing was due or sync is not configured."""
    factory = factory or session_factory()
    try:
        client = gitea or GiteaIssues()
    except (KeyError, ValueError):
        return False
    interval = interval or timedelta(seconds=max(30, int(os.getenv("GITEA_ISSUE_SYNC_INTERVAL", "60"))))
    started = now or datetime.now(timezone.utc)
    try:
        project_id = claim(factory, client.base, started, interval)
        if project_id is None:
            return False
        try:
            Pass(factory, client, project_id, started).run()
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            log.warning("Issue sync for project %s failed (%s)", project_id, error_text(exc))
            with factory() as db, db.begin():
                sync = db.get(IssueSync, project_id)
                if sync is not None:
                    sync.last_error = error_text(exc)
        finally:
            with factory() as db, db.begin():
                sync = db.get(IssueSync, project_id)
                if sync is not None:
                    sync.lease_until = None
        return True
    finally:
        if gitea is None:
            client.close()


def mark_due(db, repository_ids, now=None):
    """Make issue sync for these repositories due immediately (webhook hint, payload not trusted)."""
    if not repository_ids:
        return
    for sync in db.scalars(select(IssueSync).where(IssueSync.repository_id.in_(repository_ids))):
        sync.sync_after = now or datetime.now(timezone.utc)

