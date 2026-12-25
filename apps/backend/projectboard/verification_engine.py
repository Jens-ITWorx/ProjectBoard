"""Verification results. PB-1202: criteria, evidence and reviews load in three queries for any number of tasks."""
from collections import defaultdict
from sqlalchemy import select
from .verification_models import Criterion,Evidence,Review

CHUNK=500  # keeps IN lists a sane size; a project with N tasks costs 3 queries per CHUNK tasks


def evaluate_many(db,task_ids):
    """Return {task_id: {"passed", "criteria"}} for every id, with the same shape and order as evaluate()."""
    ids=list(dict.fromkeys(task_ids))
    out={tid:{"passed":True,"criteria":[]} for tid in ids}
    for start in range(0,len(ids),CHUNK):
        chunk=ids[start:start+CHUNK]
        criteria=list(db.scalars(select(Criterion).where(Criterion.task_id.in_(chunk),Criterion.active.is_(True)).order_by(*Criterion.in_order())))
        if not criteria: continue
        evidence=list(db.scalars(select(Evidence).where(Evidence.criterion_id.in_([c.id for c in criteria])).order_by(Evidence.created_at,Evidence.id)))
        reviews=defaultdict(list)
        if evidence:
            for r in db.scalars(select(Review).where(Review.evidence_id.in_([e.id for e in evidence])).order_by(Review.created_at.desc(),Review.id.desc())):
                reviews[r.evidence_id].append(r)
        by_criterion=defaultdict(list)
        for e in evidence:
            rs=reviews[e.id]
            by_criterion[e.criterion_id].append({"id":e.id,"kind":e.kind,"reference":e.reference,"attestation":e.attestation,"submitted_by":e.submitted_by,"decision":rs[0].decision if rs else "pending","self_reviewed":bool(rs and rs[0].self_review),"reviews":[{"id":r.id,"decision":r.decision,"reviewer":r.reviewer,"note":r.note,"created_at":r.created_at,"self_review":bool(r.self_review)} for r in rs]})
        for c in criteria:
            items=by_criterion[c.id]
            out[c.task_id]["criteria"].append({"id":c.id,"description":c.description,"required":c.required,"passed":any(e["decision"]=="approved" for e in items),"evidence":items})
    for result in out.values():
        result["passed"]=all(c["passed"] for c in result["criteria"] if c["required"])
    return out


def evaluate(db,task_id):
    return evaluate_many(db,[task_id])[task_id]


def missing_required(task_id):
    """Same latest-review ordering as evaluate_many, without loading evidence bodies."""
    latest = (select(Review.decision).where(Review.evidence_id == Evidence.id)
              .order_by(Review.created_at.desc(), Review.id.desc()).limit(1).correlate(Evidence).scalar_subquery())
    passed = select(Evidence.id).where(Evidence.criterion_id == Criterion.id, latest == "approved").exists()
    return select(Criterion.id).where(Criterion.task_id == task_id, Criterion.active.is_(True),
                                      Criterion.required.is_(True), ~passed).exists()


def status_error(db, task, status):
    from .core_models import Task
    from .task_details import ChecklistItem, TaskDependency
    if status not in {"ready", "in_progress", "verification", "done"}:
        return None
    if task.blocker:
        return "Task has an unresolved blocker"
    checks = [
        (select(Task.id).join(TaskDependency, TaskDependency.prerequisite_id == Task.id)
         .where(TaskDependency.task_id == task.id, Task.status != "done").exists(),
         "Prerequisites not completed")
    ]
    if status == "done":
        checks.extend([
            (missing_required(task.id), "Required acceptance criteria not verified"),
            (select(ChecklistItem.id).where(ChecklistItem.task_id == task.id,
                                            ChecklistItem.done.is_(False)).exists(), "Checklist incomplete"),
            (select(Task.id).where(Task.parent_id == task.id, Task.status.not_in(["done", "cancelled"])).exists(),
             "Subtasks incomplete"),
        ])
    results = db.execute(select(*(expr for expr, _ in checks))).one()
    return next((reason for blocked, (_, reason) in zip(results, checks) if blocked), None)


def restart_verification(db, task_id):
    """Keep earlier evidence for audit, but require a new submission after completion."""
    has_evidence = select(Evidence.id).where(Evidence.criterion_id == Criterion.id).exists()
    previous = db.scalars(select(Criterion).where(
        Criterion.task_id == task_id, Criterion.active.is_(True),
        Criterion.required.is_(True), has_evidence,
    )).all()
    for old in previous:
        old.active = False
        db.add(Criterion(task_id=task_id, description=old.description,
                         required=True, supersedes_id=old.id))
