"""PB-1302: turn change-log rows into readable activity: who, which task, what changed.

The change log stores a full snapshot per write. For an update, the previous snapshot of the same row (one
correlated lookup per page, backed by ix_context_change_row) gives the changed fields. Names and tasks are
resolved in a few batched queries per page, never per row.
"""
from uuid import UUID
from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import aliased
from .context_changes import ContextChange
from .core_models import Task
from .models import Membership

# Fields whose old and new values are short and meaningful to show; other changed fields are named only.
VALUE_FIELDS = {"status", "priority", "title", "name", "assignee", "due_date", "done", "required", "active", "decision", "state", "permission", "blocker"}
# Bookkeeping columns nobody needs to read about.
IGNORED = {"id", "project_id", "task_id", "number", "board_position", "board_slot", "position", "next_task_number", "updated_at", "created_at", "version", "supersedes_id", "record"}
TASK_ENTITIES = {"checklist_item", "task_dependency", "verification_criterion", "task_plan", "agent_event", "task_comment", "task_repeat"}


def row_key(column):
    return func.coalesce(column.op("->>")(literal_column("'id'")), column.op("->>")(literal_column("'task_id'")))


def changes(before: dict | None, after: dict) -> list[dict]:
    if not before:
        return []
    out = []
    for field in sorted(set(before) | set(after)):
        if field in IGNORED or before.get(field) == after.get(field):
            continue
        item = {"field": field}
        if field in VALUE_FIELDS:
            item["from"], item["to"] = before.get(field), after.get(field)
        out.append(item)
    return out


def actors(db, workspace_id: UUID, subjects: set[str]) -> dict[str, dict]:
    """Readable names: an agent's name, a member's display name, else the subject itself."""
    from .agent_models import Agent
    found: dict[str, dict] = {}
    if not subjects:
        return found
    for subject, name in db.execute(select(Membership.subject, Membership.display_name).where(Membership.workspace_id == workspace_id, Membership.subject.in_(subjects))):
        found[subject] = {"subject": subject, "name": name or subject, "kind": "member"}
    for subject, name in db.execute(select(Agent.subject, Agent.name).where(Agent.workspace_id == workspace_id, Agent.subject.in_(subjects))):
        found[subject] = {"subject": subject, "name": name or subject, "kind": "agent"}
    for subject in subjects - set(found):
        found[subject] = {"subject": subject, "name": subject, "kind": "unknown"}
    return found


def describe(db, project, rows: list[ContextChange], *, projects=None) -> list[dict]:
    from .verification_models import Criterion, Evidence
    from .repository_models import Repository
    previous: dict[int, dict] = {}
    updates = [r.seq for r in rows if r.operation == "UPDATE"]
    if updates:
        c, p = aliased(ContextChange), aliased(ContextChange)
        prev = (select(p.record).where(p.project_id == c.project_id, p.entity == c.entity, row_key(p.record) == row_key(c.record), p.seq < c.seq)
                .order_by(p.seq.desc()).limit(1).correlate(c).scalar_subquery())
        previous = {seq: record for seq, record in db.execute(select(c.seq, prev).where(c.seq.in_(updates))) if isinstance(record, dict)}

    # Which task each row is about.
    task_of: dict[int, str] = {}
    evidence_ids, criterion_ids = {}, {}
    for r in rows:
        rec = r.record
        if r.entity == "task":
            task_of[r.seq] = rec.get("id")
        elif r.entity in TASK_ENTITIES and rec.get("task_id"):
            task_of[r.seq] = rec["task_id"]
        elif r.entity == "verification_evidence":
            criterion_ids[r.seq] = rec.get("criterion_id")
        elif r.entity == "verification_review":
            evidence_ids[r.seq] = rec.get("evidence_id")
    if evidence_ids:
        crit_by_ev = {str(e): str(c) for e, c in db.execute(select(Evidence.id, Evidence.criterion_id).where(Evidence.id.in_({UUID(v) for v in evidence_ids.values() if v})))}
        criterion_ids.update({seq: crit_by_ev.get(ev) for seq, ev in evidence_ids.items()})
    if criterion_ids:
        task_by_crit = {str(c): str(t) for c, t in db.execute(select(Criterion.id, Criterion.task_id).where(Criterion.id.in_({UUID(v) for v in criterion_ids.values() if v})))}
        task_of.update({seq: task_by_crit[c] for seq, c in criterion_ids.items() if c in task_by_crit})
    wanted = {v for v in task_of.values() if v} | {r.record["prerequisite_id"] for r in rows if r.entity == "task_dependency" and r.record.get("prerequisite_id")}
    eligible = Task.project_id.in_(list(projects)) if projects else Task.project_id == project.id
    tasks = {str(t.id): t for t in db.scalars(select(Task).where(eligible, Task.id.in_({UUID(v) for v in wanted})))} if wanted else {}
    repos = {}
    repo_ids = {UUID(r.record["repository_id"]) for r in rows if r.entity in {"project_repository", "repository_activity"} and r.record.get("repository_id")}
    if repo_ids:
        repos = {str(i): n for i, n in db.execute(select(Repository.id, Repository.full_name).where(Repository.id.in_(repo_ids), Repository.workspace_id == project.workspace_id))}
    diffs = {r.seq: changes(previous.get(r.seq), r.record) for r in rows if r.operation == "UPDATE"}
    assignees = {str(c[k]) for cs in diffs.values() for c in cs if c["field"] == "assignee" for k in ("from", "to") if c.get(k)}
    names = actors(db, project.workspace_id, {r.actor for r in rows if r.actor} | assignees)
    for cs in diffs.values():
        for c in cs:
            if c["field"] == "assignee":
                for k in ("from", "to"):
                    if c.get(k):
                        c[k] = names[str(c[k])]["name"]

    out = []
    for r in rows:
        rec = r.record
        if projects:
            project = projects[r.project_id]
        tid = task_of.get(r.seq)
        task = tasks.get(tid) if tid else None
        if task is not None:
            task_ref = {"id": str(task.id), "key": f"{project.key}-{task.number:04d}", "title": task.title, "exists": True}
        elif r.entity == "task":  # deleted task: the snapshot still has its number and title
            task_ref = {"id": rec.get("id"), "key": f"{project.key}-{int(rec.get('number') or 0):04d}", "title": rec.get("title", ""), "exists": False}
        else:
            task_ref = None
        label = {
            "checklist_item": rec.get("title"), "verification_criterion": rec.get("description"), "milestone": rec.get("name"),
            "verification_evidence": rec.get("reference"), "verification_review": rec.get("note"), "agent_event": rec.get("note"),
            "repository_activity": rec.get("title"), "project": rec.get("name"),
            "project_repository": repos.get(str(rec.get("repository_id"))), "task_dependency": None,
            # PB-1415: the start of the comment, on one line.
            "task_comment": " ".join(str(rec.get("body") or "").split())[:140] or None,
        }.get(r.entity)
        detail = {}
        if r.entity == "verification_review":
            detail["decision"] = rec.get("decision")
        elif r.entity == "agent_event":
            detail["action"] = rec.get("action")
        elif r.entity == "verification_evidence":
            detail["kind"] = rec.get("kind")
        elif r.entity == "task_dependency":
            pre = tasks.get(str(rec.get("prerequisite_id")))
            label = f"{project.key}-{pre.number:04d} {pre.title}" if pre is not None else None
        elif r.entity == "repository_activity":
            detail["kind"] = rec.get("kind")
        out.append({
            "seq": r.seq, "entity": r.entity, "operation": r.operation.lower(), "recorded_at": r.recorded_at,
            "actor": names.get(r.actor) if r.actor else None, "task": task_ref, "label": (label or "")[:300] or None,
            "detail": detail, "changes": diffs.get(r.seq, []),
            # An update whose only differences are bookkeeping columns (task counter, board order): nothing to read.
            "quiet": r.operation == "UPDATE" and r.seq in previous and not diffs.get(r.seq),
        })
    return out


# PB-1407: field edits to one task by one person within this many seconds read as one change.
GROUP_SECONDS = 600


def _merge_key(e: dict):
    if e["entity"] in {"task", "task_plan"} and e["operation"] != "delete" and e.get("task"):
        return ((e.get("actor") or {}).get("subject"), e["task"]["id"])
    return None


def group(events: list[dict]) -> list[dict]:
    """Readable activity, newest first: quiet bookkeeping rows dropped and quick successive edits of one task by the
    same person merged (a task created with its plan, or status then assignee). `seqs` lists every merged row; a field
    changed twice shows its oldest 'from' and newest 'to'. A merged creation lists no changes (PB-1423)."""
    out: list[dict] = []
    keys: list = []
    for e in events:
        if e.get("quiet"):
            continue
        key = _merge_key(e)
        last = out[-1] if out else None
        oldest = last and last["_oldest"]
        if (key is not None and last is not None and keys[-1] == key and oldest and e.get("recorded_at")
                and abs((oldest - e["recorded_at"]).total_seconds()) <= GROUP_SECONDS):
            last["seqs"].append(e["seq"])
            last["_oldest"] = e["recorded_at"]
            last["unread"] = last.get("unread", False) or e.get("unread", False)
            if e["entity"] == "task" and e["operation"] == "insert":
                last["operation"] = "insert"
            last["entity"] = "task"
            fields = {c["field"]: c for c in last["changes"]}
            for c in e["changes"]:
                if c["field"] in fields:
                    if "from" in c:
                        fields[c["field"]]["from"] = c["from"]
                else:
                    last["changes"].append(dict(c))
            last["changes"] = [c for c in last["changes"] if "from" not in c or c.get("from") != c.get("to")]
            continue
        item = {**e, "changes": [dict(c) for c in e["changes"]], "seqs": [e["seq"]], "_oldest": e.get("recorded_at")}
        out.append(item)
        keys.append(key)
    for item in out:
        item.pop("_oldest", None)
        # PB-1423: a creation is one line. What was set right after it (plan, first status) is the starting state,
        # not a change to report.
        if item["entity"] == "task" and item["operation"] == "insert":
            item["changes"] = []
        item["changes"].sort(key=lambda c: c["field"])
    return out
