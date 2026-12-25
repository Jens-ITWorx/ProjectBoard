"""Internal, versioned worker protocol. The public board API stays compatible.

Hermes owns planning and recommends; a person decides. Only the separately registered
executor can claim and complete execution jobs. No endpoint merges or deploys; provider
evidence is checked independently of the executor's claims. All task transitions serialize
on the existing project lock, not on a portfolio-wide lock, and no request to Gitea is made
while that lock (or any transaction) is held: check, ask the provider, check again, write.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy import and_, func, or_, select, update

from . import responses as out
from .agent_models import Agent, AgentEvent, Lease
from .auth import execution_worker, hermes, identity, is_delegated
from .core import READ, WRITE, column_end, ensure_task_status, get_project
from .core_models import Project, Task
from .database import session_factory
from .execution_contract import (ClaimSpec, ExecutionReceipt, ExecutionSpec, FailureSpec, FinishSpec, INFRASTRUCTURE_FAILURES,
                                 LaneDecision, MAX_LOST_LEASES, PENDING_STATES, WithdrawSpec, WorkTypeBatch, claim_branch,
                                 failure_state, queue_limit, retry_delay, scope_digest)
from .execution_lanes import LANES, lane_of, pause_reason, paused_lanes, require_running
from .execution_models import HermesExecution, TaskWorkType, WorkerLane
from .issue_models import TaskComment
from .models import Workspace
from .repository_models import ProjectRepository, Repository
from .workspaces import agent_of, require_human, require_membership, workspace_access

# Separate documented machine-only contract, not part of the browser's OpenAPI SDK.
router = APIRouter(prefix="/api/v1", include_in_schema=False)
# PB-2106: what people do with an execution or a lane is part of the public API, and so is its schema.
people_router = APIRouter(prefix="/api/v1")


def now():
    return datetime.now(timezone.utc)


def aware(value):
    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


def still_pending():
    """PB-2102: the request waits for, or runs at, an executor. One that nobody picked up (again) within the limit
    no longer holds its card, even before expire_pending records that. In a paused lane nobody may pick it up, so there
    it keeps waiting; restart_waiting gives it the full time again afterwards."""
    cutoff = now() - queue_limit()
    paused = select(WorkerLane.lane).join(Project, Project.workspace_id == WorkerLane.workspace_id).where(
        Project.id == HermesExecution.project_id, WorkerLane.lane == HermesExecution.lane, WorkerLane.paused.is_(True)).exists()
    return or_(and_(HermesExecution.state == "queued", HermesExecution.updated_at > cutoff),
               and_(HermesExecution.state == "running", HermesExecution.lease_expires_at > cutoff),
               and_(HermesExecution.state.in_(PENDING_STATES), paused))


def restart_waiting(db, wid, lane):
    """A lane runs again: what waited there gets the full time to be picked up."""
    moment = now()
    waiting = update(HermesExecution).where(HermesExecution.lane == lane, HermesExecution.project_id.in_(
        select(Project.id).where(Project.workspace_id == wid))).execution_options(synchronize_session=False)
    db.execute(waiting.where(HermesExecution.state == "queued").values(updated_at=moment))
    db.execute(waiting.where(HermesExecution.state == "running", HermesExecution.lease_expires_at < moment)
               .values(lease_expires_at=moment))


def pending_execution(task_id):
    return select(HermesExecution.id).where(HermesExecution.task_id == task_id, still_pending()).exists()


def expire_pending(db, task_id):
    """Close requests that waited too long. The caller holds the project lock."""
    for job in db.scalars(select(HermesExecution).where(HermesExecution.task_id == task_id,
                                                        HermesExecution.state.in_(PENDING_STATES), ~still_pending())
                          .with_for_update()):
        job.state = "failed"
        job.failure_category, job.failure_detail = "expired", "No executor picked this request up in time"
        release(job)
        event(db, job, job.requester_id, "execution_failed", f"Execution {job.id}: {job.failure_detail}")
    db.flush()


def task_work_type(db, task_id):
    return db.get(TaskWorkType, task_id)


def classification_pending(task_id):
    return select(TaskWorkType.task_id).where(TaskWorkType.task_id == task_id, TaskWorkType.mode.is_(None),
                                             TaskWorkType.requested_mode.is_not(None)).exists()


def work_type_data(db, task_id):
    row = task_work_type(db, task_id)
    return {"work_type": row.mode if row else None,
            "classification_pending": bool(row and row.mode is None and row.requested_mode)}


@people_router.put("/projects/{pid}/execution/types", responses=out.returns(out.UpdatedCount))
def set_execution_types(pid: UUID, body: WorkTypeBatch, subject: str = Depends(identity)):
    """Owner/admin explicit work-kind assignment; suitable for bulk authorized intake.
    No worker identity can reclassify its own proposal as analysis.
    """
    with session_factory()() as db, db.begin():
        p = get_project(db, pid, subject, WRITE, lock=True)
        require_human(db, p.workspace_id, subject)
        require_membership(db, p.workspace_id, subject, {"owner", "admin"})
        ids = [item.task_id for item in body.items]
        actual = set(db.scalars(select(Task.id).where(Task.project_id == pid, Task.id.in_(ids))))
        if actual != set(ids):
            raise HTTPException(404, "Work type scope includes another project or unknown task")
        for item in body.items:
            row = task_work_type(db, item.task_id)
            if row is not None and row.mode == item.mode and not row.requested_mode:
                continue
            if db.scalar(select(pending_execution(item.task_id))):
                raise HTTPException(409, "Wait for the pending executor before reclassifying this task")
            if item.mode == "analysis" and latest_execution(db, item.task_id) is not None:
                raise HTTPException(409, "Execution-backed task cannot be reclassified as analysis")
            if row is None:
                row = TaskWorkType(task_id=item.task_id, updated_by=subject, updated_at=now())
                db.add(row)
            row.mode, row.requested_mode, row.updated_by, row.updated_at = item.mode, None, subject, now()
        return {"updated": len(ids)}


def latest_execution(db, task_id):
    """The execution that counts for this card. After a person withdrew the last one there is none: earlier attempts
    are history, and the card follows the normal rules again."""
    job = db.scalar(select(HermesExecution).where(HermesExecution.task_id == task_id)
                    .order_by(HermesExecution.created_at.desc(), HermesExecution.id.desc()).limit(1))
    return None if job is None or job.state == "withdrawn" else job


def public_job(job):
    if job is None:
        return None
    return {"id": job.id, "project_id": job.project_id, "task_id": job.task_id, "repository_id": job.repository_id,
            "mode": job.spec["mode"], "repository": job.spec["repository"], "instance": job.spec["instance"],
            "base_sha": job.spec["base_sha"], "source_sha": job.spec.get("source_sha"), "state": job.state,
            "attempts": job.attempts, "lost_leases": job.lost_leases, "retry_after": aware(job.retry_after),
            "lane": job.lane, "policy_revision": job.policy_revision,
            "scope_digest": job.scope_digest,
            "receipt": {k: v for k, v in job.receipt.items() if k != "receipt_fingerprint"} if job.receipt else None,
            "failure_category": job.failure_category, "failure_detail": job.failure_detail,
            "review_decision": job.review_decision, "reviewed_at": aware(job.reviewed_at),
            # PB-2102: a recommendation, not an approval; true when the worker that asked for the change wrote it.
            "self_review": job.reviewer_id == job.requester_id if job.reviewer_id else None,
            "created_at": aware(job.created_at), "updated_at": aware(job.updated_at),
            "lease_expires_at": aware(job.lease_expires_at) if job.state == "running" else None}


def project_task(db, pid, tid, subject, write=False):
    p = get_project(db, pid, subject, WRITE if write else READ, lock=write)
    t = db.scalar(select(Task).where(Task.id == tid, Task.project_id == pid))
    if t is None:
        raise HTTPException(404, "Task not found")
    return p, t


def worker(db, p, subject, kind):
    if not is_delegated(subject) or not kind(subject):
        raise HTTPException(403, "Restricted execution identity")
    a = agent_of(db, p.workspace_id, subject)
    if a is None:
        raise HTTPException(403, "Worker grant required")
    db.refresh(a, with_for_update=True)
    if a.permission != "claim" or str(p.id) not in (a.project_ids or []):
        raise HTTPException(403, "Explicit project claim grant required")
    return a


def event(db, job, actor_id, action, note):
    db.add(AgentEvent(project_id=job.project_id, task_id=job.task_id, agent_id=actor_id,
                      action=action, note=note, created_at=now()))


def release(job):
    job.lease_token = None
    job.lease_expires_at = None
    job.updated_at = now()


def stale(db, job, actor, reason):
    job.state = "stale"
    job.failure_category = "stale"
    job.failure_detail = reason
    release(job)
    event(db, job, actor.id, "execution_stale", reason)
    return JSONResponse(status_code=409, content={"detail": reason})


def find_repository(db, p, spec):
    rows = list(db.scalars(select(Repository).join(ProjectRepository, ProjectRepository.repository_id == Repository.id)
                          .where(ProjectRepository.project_id == p.id, Repository.workspace_id == p.workspace_id,
                                 Repository.provider == "gitea", Repository.full_name == spec.repository,
                                 Repository.instance == spec.instance)))
    if len(rows) != 1 or any(part in {".", ".."} for part in spec.repository.split("/")):
        raise HTTPException(409, "Name an exact linked Gitea repository and instance")
    return rows[0]


def current_context(db, p, t, job):
    from .agent_routes import guard, snapshot
    requester = db.get(Agent, job.requester_id)
    if requester is None:
        return False
    db.refresh(requester, with_for_update=True)
    if requester.permission != "claim" or str(p.id) not in (requester.project_ids or []):
        return False
    try:
        require_membership(db, p.workspace_id, requester.subject, WRITE, project_id=p.id)
        guard(db, p, t, requester.subject, requester.task_mode)
        # Human/Gitea comments can change instructions while the independent worker is running.
        if job.state in PENDING_STATES and db.scalar(select(TaskComment.id).where(TaskComment.task_id == t.id,
                                                  TaskComment.created_at > job.created_at,
                                                  TaskComment.author_kind != "agent").limit(1)) is not None:
            return False
        repo = find_repository(db, p, ExecutionSpec.model_validate(job.spec))
    except HTTPException:
        return False
    return repo.id == job.repository_id and t.status == "in_progress" and snapshot(db, t) == job.claim_snapshot


def claim_valid(job, actor, token):
    return (job.state == "running" and job.executor_id == actor.id and job.lease_token == token
            and job.lease_expires_at is not None and aware(job.lease_expires_at) > now())


def job_scope(db, pid, tid, jid, subject):
    p, t = project_task(db, pid, tid, subject, True)
    a = worker(db, p, subject, execution_worker)
    job = db.scalar(select(HermesExecution).where(HermesExecution.id == jid, HermesExecution.project_id == pid,
                                                   HermesExecution.task_id == tid).with_for_update())
    if job is None or job.requester_id == a.id:
        raise HTTPException(404, "Execution not found")
    return p, t, a, job


@router.post("/projects/{pid}/tasks/{tid}/execution/request", status_code=201)
def request_execution(pid: UUID, tid: UUID, body: ExecutionSpec, subject: str = Depends(identity),
                      x_task_lease: str | None = Header(None)):
    from .agent_routes import guard, snapshot
    from .lease_guard import enforce_lease
    with session_factory()() as db, db.begin():
        p, t = project_task(db, pid, tid, subject, True)
        a = worker(db, p, subject, hermes)
        row = task_work_type(db, tid)
        if row is not None and row.mode is not None and row.mode != body.mode:
            raise HTTPException(409, "Execution mode conflicts with the author-defined task type")
        repo = find_repository(db, p, body)
        requested = body.model_dump(mode="json")
        prior = db.get(HermesExecution, body.request_id)
        if prior is not None:
            if (prior.project_id, prior.task_id, prior.requester_id, prior.spec) != (pid, tid, a.id, requested):
                raise HTTPException(409, "Execution request identity conflict")
            return public_job(prior)
        guard(db, p, t, subject, a.task_mode)
        enforce_lease(db, p, tid, subject, x_task_lease, agent_required=True)
        require_running(db, p.workspace_id, lane_of(t.priority))
        expire_pending(db, tid)
        if t.status != "in_progress" or db.scalar(select(pending_execution(tid))):
            raise HTTPException(409, "Active execution already exists or task unavailable")
        current_snapshot = snapshot(db, t)
        if db.get(Lease, tid).claim_snapshot != current_snapshot:
            raise HTTPException(409, "A fresh context-bound Hermes claim is required for execution")
        # Exact repeated failed proposals do not create an endless sequence of execution jobs. A change that was never
        # judged (no network, no executor) may be sent again; agent_routes.attempts bounds how often.
        last = latest_execution(db, tid)
        if (last is not None and last.claim_snapshot == current_snapshot and last.state in {"failed", "validated"}
                and last.failure_category not in INFRASTRUCTURE_FAILURES):
            previous_spec = {k: v for k, v in last.spec.items() if k not in {"request_id", "note"}}
            current_spec = {k: v for k, v in requested.items() if k not in {"request_id", "note"}}
            if previous_spec == current_spec:
                raise HTTPException(409, "Identical execution already has a terminal result; inspect it first")
        stamp = now()
        job = HermesExecution(id=body.request_id, project_id=pid, task_id=tid, repository_id=repo.id,
                              requester_id=a.id, spec=requested, claim_snapshot=current_snapshot,
                              scope_digest=scope_digest(pid, tid, current_snapshot, body), state="queued",
                              lane=lane_of(t.priority),
                              attempts=0, lost_leases=0, created_at=stamp, updated_at=stamp)
        db.add(job)
        db.delete(db.get(Lease, tid))
        event(db, job, a.id, "execution_requested", f"Execution {job.id} queued ({body.mode})")
        db.add(TaskComment(task_id=tid, author=subject, author_kind="agent",
                           body=f"Execution {job.id} queued for an independent executor ({body.mode}). "
                                "No implementation or tests are claimed yet.",
                           created_at=stamp, issue_state=None))
        db.flush()
        return public_job(job)


@router.get("/projects/{pid}/tasks/{tid}/execution/status")
def execution_status(pid: UUID, tid: UUID, subject: str = Depends(identity)):
    with session_factory()() as db:
        project_task(db, pid, tid, subject)
        return {"execution": public_job(latest_execution(db, tid)), **work_type_data(db, tid)}


@router.get("/workspaces/{wid}/execution/queue")
def execution_queue(wid: UUID, subject: str = Depends(identity), offset: int = Query(0, ge=0),
                    limit: int = Query(50, ge=1, le=50)):
    if not execution_worker(subject) or not is_delegated(subject):
        raise HTTPException(403, "Restricted executor identity")
    with session_factory()() as db:
        _, a = workspace_access(db, wid, subject, WRITE)
        if a is None or a.permission != "claim" or not a.project_ids:
            raise HTTPException(403, "Explicit executor project grants required")
        rows = list(db.scalars(select(HermesExecution).join(Project, Project.id == HermesExecution.project_id)
                              .where(Project.workspace_id == wid, Project.id.in_([UUID(v) for v in a.project_ids]),
                                     Project.status.not_in(("paused", "archived")), still_pending(),
                                     HermesExecution.lane.not_in(paused_lanes(db, wid)),
                                     or_(and_(HermesExecution.state == "queued",
                                              or_(HermesExecution.retry_after.is_(None), HermesExecution.retry_after <= now())),
                                         and_(HermesExecution.state == "running",
                                              HermesExecution.lease_expires_at <= now())))
                              .order_by(HermesExecution.created_at, HermesExecution.id).offset(offset).limit(limit+1)))
        return {"jobs": [public_job(job) for job in rows[:limit]],
                "next_offset": offset + limit if len(rows) > limit else None}


@router.get("/workspaces/{wid}/execution/catalog")
def execution_catalog(wid: UUID, subject: str = Depends(identity), offset: int = Query(0, ge=0),
                      limit: int = Query(100, ge=1, le=100)):
    if not execution_worker(subject) or not is_delegated(subject):
        raise HTTPException(403, "Restricted executor identity")
    with session_factory()() as db:
        _, a = workspace_access(db, wid, subject, WRITE)
        if a is None or a.permission != "claim" or not a.project_ids:
            raise HTTPException(403, "Explicit executor project grants required")
        rows = list(db.execute(select(Repository, Project.id).join(ProjectRepository, ProjectRepository.repository_id == Repository.id)
                               .join(Project, Project.id == ProjectRepository.project_id)
                               .where(Project.workspace_id == wid, Repository.workspace_id == wid,
                                      Project.id.in_([UUID(v) for v in a.project_ids]), Project.status != "archived")
                               .order_by(Repository.id, Project.id).offset(offset).limit(limit+1)))
        return {"repositories": [{"repository_id": repo.id, "project_id": pid, "provider": repo.provider,
                                  "repository": repo.full_name, "instance": repo.instance, "default_branch": repo.default_branch}
                                 for repo, pid in rows[:limit]],
                "next_offset": offset + limit if len(rows) > limit else None}


@router.get("/workspaces/{wid}/execution/summary")
def execution_summary(wid: UUID, subject: str = Depends(identity)):
    if not execution_worker(subject) or not is_delegated(subject):
        raise HTTPException(403, "Restricted executor identity")
    with session_factory()() as db:
        _, a = workspace_access(db, wid, subject, WRITE)
        if a is None or a.permission != "claim" or not a.project_ids:
            raise HTTPException(403, "Explicit executor project grants required")
        query = (select(HermesExecution.state, func.count()).join(Project, Project.id == HermesExecution.project_id)
                 .where(Project.workspace_id == wid, Project.id.in_([UUID(v) for v in a.project_ids]),
                        HermesExecution.state != "withdrawn")
                 .group_by(HermesExecution.state))
        counts = {name: 0 for name in ("queued", "running", "validated", "failed", "stale")}
        for state, count in db.execute(query):
            if state not in counts:
                raise HTTPException(503, "Unknown execution state")
            counts[state] = count
        counts["classification_pending"] = db.scalar(select(func.count(TaskWorkType.task_id))
            .join(Task, Task.id == TaskWorkType.task_id).join(Project, Project.id == Task.project_id)
            .where(Project.workspace_id == wid, Project.id.in_([UUID(v) for v in a.project_ids]),
                   TaskWorkType.mode.is_(None), TaskWorkType.requested_mode.is_not(None),
                   Task.status.not_in(("done", "cancelled"))))
        return {"counts": counts}


def granted_job(job):
    return {**public_job(job), "token": job.lease_token, "spec": job.spec,
            "branch": claim_branch(job.id, job.attempts)}


@router.post("/projects/{pid}/tasks/{tid}/execution/{jid}/claim")
def claim_execution(pid: UUID, tid: UUID, jid: UUID, body: ClaimSpec, subject: str = Depends(identity)):
    with session_factory()() as db, db.begin():
        p, t, a, job = job_scope(db, pid, tid, jid, subject)
        if job.state not in PENDING_STATES:
            raise HTTPException(409, "Execution is terminal")
        expire_pending(db, tid)
        if job.state not in PENDING_STATES:
            return JSONResponse(status_code=409, content={"detail": job.failure_detail})
        require_running(db, p.workspace_id, job.lane)
        if not current_context(db, p, t, job):
            return stale(db, job, a, "Task or repository context changed before execution")
        if job.state == "running" and aware(job.lease_expires_at) > now():
            if claim_valid(job, a, body.token):
                return granted_job(job)
            raise HTTPException(409, "Execution already claimed")
        if job.lease_token == body.token:
            raise HTTPException(409, "Execution lease expired")
        if job.retry_after is not None and aware(job.retry_after) > now():
            raise HTTPException(409, "Execution retry is waiting for backoff")
        if job.state == "running":
            job.lost_leases += 1
        if job.lost_leases >= MAX_LOST_LEASES:
            job.state = "failed"
            job.failure_category, job.failure_detail = "transport", "Executor repeatedly vanished without a checkpoint"
            release(job)
            event(db, job, a.id, "execution_failed", job.failure_detail)
            return JSONResponse(status_code=409, content={"detail": job.failure_detail})
        job.state = "running"
        job.retry_after = None
        job.executor_id, job.lease_token = a.id, body.token
        job.attempts += 1
        job.policy_revision = body.policy_revision
        job.lease_expires_at = now() + timedelta(seconds=body.seconds)
        job.updated_at = now()
        event(db, job, a.id, "execution_claim", f"Execution {job.id} attempt {job.attempts}")
        return granted_job(job)


@router.post("/projects/{pid}/tasks/{tid}/execution/{jid}/heartbeat")
def heartbeat_execution(pid: UUID, tid: UUID, jid: UUID, body: ClaimSpec, subject: str = Depends(identity)):
    with session_factory()() as db, db.begin():
        p, t, a, job = job_scope(db, pid, tid, jid, subject)
        if not claim_valid(job, a, body.token) or body.policy_revision != job.policy_revision:
            raise HTTPException(409, "Execution lease invalid or expired")
        if not current_context(db, p, t, job):
            return stale(db, job, a, "Task or repository context changed during execution")
        paused = pause_reason(db, p.workspace_id, job.lane)
        if paused is not None:
            # Stop now; the request waits in the queue until the lane runs again.
            job.state = "queued"
            release(job)
            event(db, job, a.id, "execution_paused", f"Execution {job.id}: {paused}")
            return JSONResponse(status_code=409, content={"detail": paused})
        job.lease_expires_at = now() + timedelta(seconds=body.seconds)
        job.updated_at = now()
        return {"expires_at": job.lease_expires_at}


@router.post("/projects/{pid}/tasks/{tid}/execution/{jid}/fail")
def fail_execution(pid: UUID, tid: UUID, jid: UUID, body: FailureSpec, subject: str = Depends(identity)):
    with session_factory()() as db, db.begin():
        p, t, a, job = job_scope(db, pid, tid, jid, subject)
        if not claim_valid(job, a, body.token):
            raise HTTPException(409, "Execution lease invalid or expired")
        if not current_context(db, p, t, job) or body.category == "stale":
            return stale(db, job, a, "Task, repository or base revision changed")
        job.state = failure_state(body.category in {"transport", "capacity"}, job.attempts)
        job.lost_leases = 0
        job.retry_after = now() + timedelta(seconds=retry_delay(job.attempts)) if job.state == "queued" else None
        job.failure_category, job.failure_detail = body.category, body.detail
        release(job)
        event(db, job, a.id, "execution_retry" if job.state == "queued" else "execution_failed",
              f"Execution {job.id}: {body.category}")
        return public_job(job)


@people_router.post("/projects/{pid}/tasks/{tid}/execution/{jid}/withdraw", responses=out.returns(out.ExecutionOut))
def withdraw_execution(pid: UUID, tid: UUID, jid: UUID, body: WithdrawSpec, subject: str = Depends(identity)):
    """PB-2102: the way out for a person. An owner or admin takes the card back from the executor, whatever state the
    request is in; a running attempt loses its lease, and its result is refused. The record stays for the audit."""
    with session_factory()() as db, db.begin():
        p, t = project_task(db, pid, tid, subject, True)
        require_human(db, p.workspace_id, subject)
        require_membership(db, p.workspace_id, subject, {"owner", "admin"})
        job = db.scalar(select(HermesExecution).where(HermesExecution.id == jid, HermesExecution.project_id == pid,
                                                       HermesExecution.task_id == tid).with_for_update())
        if job is None:
            raise HTTPException(404, "Execution not found")
        if job.state == "withdrawn":
            return public_job(job)
        reason = body.reason.strip()
        if not reason:
            raise HTTPException(422, "A reason is required")
        current = latest_execution(db, tid)
        if t.status == "done" or current is None or current.id != job.id:
            raise HTTPException(409, "Only the current execution of an open task can be withdrawn")
        job.state = "withdrawn"
        job.failure_category, job.failure_detail = "withdrawn", reason
        release(job)
        # The journal records who did this; the comment tells the next worker why.
        db.add(TaskComment(task_id=tid, author=subject, author_kind="member", body=f"Execution {job.id} withdrawn: {reason}",
                           created_at=now(), issue_state=None))
        db.flush()
        return public_job(job)


def lane_data(lane, row):
    return {"lane": lane, "paused": bool(row and row.paused), "reason": row.reason if row else "",
            "revision": row.revision if row else None, "updated_by": row.updated_by if row else None,
            "updated_at": aware(row.updated_at) if row else None}


@people_router.get("/workspaces/{wid}/worker-lanes", responses=out.returns(out.WorkerLanes))
def worker_lanes(wid: UUID, subject: str = Depends(identity)):
    with session_factory()() as db:
        workspace_access(db, wid, subject, READ)
        return {"lanes": [lane_data(lane, db.get(WorkerLane, (wid, lane))) for lane in LANES]}


@people_router.put("/workspaces/{wid}/worker-lanes/{lane}", responses=out.returns(out.WorkerLaneOut))
def set_worker_lane(wid: UUID, lane: Literal["standard", "complex"], body: LaneDecision, subject: str = Depends(identity)):
    """PB-2102: record the Engineering Dashboard's decision to stop or start a lane. Its own delegated client
    ("dashboard:...", with a claim grant) may set it, and so may an owner or admin. A worker never can."""
    with session_factory()() as db, db.begin():
        member, a = workspace_access(db, wid, subject, WRITE)
        dashboard = a is not None and a.permission == "claim" and subject.startswith("dashboard:") and is_delegated(subject)
        if not dashboard and (a is not None or member.role not in {"owner", "admin"}):
            raise HTTPException(403, "Only the dashboard, an owner or an admin decides about a worker lane")
        db.scalar(select(Workspace).where(Workspace.id == wid).with_for_update())
        row = db.get(WorkerLane, (wid, lane))
        if row is None:
            row = WorkerLane(workspace_id=wid, lane=lane)
            db.add(row)
        elif body.revision is not None and row.revision is not None and body.revision < row.revision:
            raise HTTPException(409, "A newer decision is already in force")
        elif row.paused and not body.paused:
            restart_waiting(db, wid, lane)
        row.paused, row.reason, row.updated_by, row.updated_at = body.paused, body.reason.strip(), subject, now()
        if body.revision is not None:
            row.revision = body.revision
        db.flush()
        return lane_data(lane, row)


class ProviderContextChanged(HTTPException):
    """Provider independently confirmed an immutable ref no longer matches."""


@dataclass(frozen=True)
class ProviderTarget:
    """What to check at the provider, copied out of the transaction that validated it."""
    provider: str
    instance: str
    full_name: str
    default_branch: str
    base_sha: str


def provider_target(db, job):
    repo = db.get(Repository, job.repository_id)
    if repo is None:
        raise HTTPException(409, "Repository provider mismatch")
    return ProviderTarget(repo.provider, repo.instance, repo.full_name, repo.default_branch, job.spec["base_sha"])


def provider_evidence(target, candidate_sha, branch, *, check_ci=False):
    """Independently verify the exact current refs through the existing read-only provider.
    Never call this inside a transaction: Gitea may take long, and every other write in the project would wait."""
    from .code_routes import gitea, repository_url, resolve_review_ref
    from .attestation import attest, ci_requirements
    from urllib.parse import quote
    provider = gitea()
    if target.instance.rstrip("/") != provider.base or target.provider != "gitea":
        raise HTTPException(409, "Repository provider mismatch")
    try:
        base = resolve_review_ref(provider, target.full_name, target.default_branch, target.default_branch)
        if base != target.base_sha:
            raise ProviderContextChanged(409, "Default branch changed; review the new base")
        if branch:
            url = repository_url(provider, target.full_name) + "/branches/" + quote(branch, safe="")
            with httpx.Client(timeout=15, follow_redirects=False, trust_env=False) as client:
                response = client.get(url, headers={"Authorization": "token " + provider.token})
                response.raise_for_status()
                if response.json()["commit"]["id"].lower() != candidate_sha:
                    raise ProviderContextChanged(409, "Published branch does not match candidate")
        elif candidate_sha != base:
            raise HTTPException(409, "Already-present candidate must be current base")
        commit = attest(provider, target.full_name, candidate_sha, "commit")
        if not commit:
            raise HTTPException(409, "Provider could not confirm exact commit")
        ci = None
        if check_ci:
            contexts = ci_requirements(target.provider, target.full_name)
            if contexts:
                ci = attest(provider, target.full_name, candidate_sha, "ci", contexts) or None
        return {"commit": commit, "ci": ci}
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        raise HTTPException(502, "Provider verification unavailable") from None


def receipt_scope(db, pid, tid, jid, body, subject, fingerprint):
    """What an executor's result must satisfy, checked before and again after the provider check.
    Returns (agent, job, answer); an answer ends the request."""
    p, t, a, job = job_scope(db, pid, tid, jid, subject)
    # Recover an already committed receipt after a lost response, without accepting a new result.
    if job.state == "validated" and job.executor_id == a.id and job.receipt and job.receipt.get("receipt_fingerprint") == fingerprint:
        return a, job, public_job(job)
    # Only the exact active attempt may complete, never a delayed or different executor result.
    if not claim_valid(job, a, body.token):
        raise HTTPException(409, "Execution lease invalid or expired")
    if not current_context(db, p, t, job):
        return a, job, stale(db, job, a, "Task or repository context changed before receipt")
    if body.scope_digest != job.scope_digest:
        raise HTTPException(409, "Execution scope mismatch")
    if body.disposition == "candidate":
        if body.branch != claim_branch(job.id, job.attempts):
            raise HTTPException(409, "Candidate branch does not belong to this execution attempt")
    elif job.spec["mode"] != "existing_patch" or body.candidate_sha != job.spec["base_sha"]:
        raise HTTPException(409, "Only an existing patch can be already present")
    return a, job, None


@router.post("/projects/{pid}/tasks/{tid}/execution/{jid}/complete")
def complete_execution(pid: UUID, tid: UUID, jid: UUID, body: ExecutionReceipt, subject: str = Depends(identity)):
    import hashlib
    import json
    fingerprint = hashlib.sha256(json.dumps(body.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()
    with session_factory()() as db, db.begin():
        _, job, answer = receipt_scope(db, pid, tid, jid, body, subject, fingerprint)
        if answer is not None:
            return answer
        target = provider_target(db, job)
    evidence = drift = None
    try:
        evidence = provider_evidence(target, body.candidate_sha, body.branch)
    except ProviderContextChanged as exc:
        drift = exc.detail
    with session_factory()() as db, db.begin():
        # The lease, the task or the grants may have changed while Gitea answered. Never attach a receipt or a stale
        # transition to an attempt that is no longer current.
        a, job, answer = receipt_scope(db, pid, tid, jid, body, subject, fingerprint)
        if answer is not None:
            return answer
        if evidence is None:
            return stale(db, job, a, drift)
        job.receipt = {**body.model_dump(mode="json", exclude={"token"}), "provider_verified": evidence,
                       "executor_id": str(a.id), "attempt": job.attempts, "recorded_at": now().isoformat(),
                       "receipt_fingerprint": fingerprint, "policy_revision": job.policy_revision}
        job.state, job.failure_category, job.failure_detail = "validated", None, None
        release(job)
        event(db, job, a.id, "execution_validated", f"Execution {job.id}: {body.candidate_sha}")
        # A validated candidate goes back to Hermes for an assessment, not to Done or Verification.
        return public_job(job)


def release_changed_claim(db, pid, tid, actor, reason):
    db.delete(db.get(Lease, tid))
    db.add(AgentEvent(project_id=pid, task_id=tid, agent_id=actor.id, action="changed",
                      note=reason, created_at=now()))


def refuse_changed(db, pid, tid, actor, reason):
    release_changed_claim(db, pid, tid, actor, reason)
    return JSONResponse(status_code=409, content={"detail": reason})


def finish_scope(db, pid, tid, body, subject):
    """What a Hermes result must satisfy. A review passes here before and again after its provider check.
    Returns (project, task, agent, job, answer); an answer ends the request."""
    from .agent_routes import comments_since_claim, guard, snapshot
    from .lease_guard import enforce_lease
    p, t = project_task(db, pid, tid, subject, True)
    a = worker(db, p, subject, hermes)
    guard(db, p, t, subject, a.task_mode)
    enforce_lease(db, p, tid, subject, str(body.token), agent_required=True)
    job = latest_execution(db, tid)
    if db.get(Lease, tid).claim_snapshot != snapshot(db, t):
        return p, t, a, job, refuse_changed(db, pid, tid, a, "Task changed since typed-finish claim; re-claim and read current instructions")
    work_type = task_work_type(db, tid)
    declared = work_type.mode if work_type else None
    if body.outcome == "analysis":
        if job is not None or declared in {"implementation", "existing_patch"}:
            raise HTTPException(409, "An execution task requires its actual receipt, not analysis-only handoff")
        if comments_since_claim(db, tid, a.id, subject):
            return p, t, a, job, refuse_changed(db, pid, tid, a, "New comments arrived during analysis; re-claim and read them before finishing")
        return p, t, a, job, None
    if (job is None or job.id != body.job_id or job.state != "validated" or not job.receipt
            or job.receipt["candidate_sha"] != body.candidate_sha or job.executor_id == a.id):
        raise HTTPException(409, "Review requires a current independently executed candidate receipt")
    if (declared is not None and declared != job.spec["mode"]) or not current_context(db, p, t, job):
        reason = "Task or repository context changed before review"
        release_changed_claim(db, pid, tid, a, reason)
        # Retain the immutable historical receipt, but stop cycling it as a valid result.
        return p, t, a, job, stale(db, job, a, reason)
    if comments_since_claim(db, tid, a.id, subject):
        # A new comment does not automatically invalidate tested code or demand another build.
        return p, t, a, job, refuse_changed(db, pid, tid, a, "New comments arrived during review; re-claim and read them before recommending")
    if body.recommendation == "merge_recommended" and job.receipt["disposition"] != "candidate":
        raise HTTPException(409, "Already-present work does not require a merge")
    if body.recommendation == "already_present" and job.receipt["disposition"] != "already_present":
        raise HTTPException(409, "Already-present evidence missing")
    return p, t, a, job, None


def deliver(db, p, t, a, subject, note, job=None):
    """Hand the card to a person: Verification, with the result on the card."""
    from .agent_routes import snapshot
    ensure_task_status(db, t, "verification")
    db.add(TaskComment(task_id=t.id, author=subject, author_kind="agent", body=note, created_at=now(), issue_state=None))
    db.add(AgentEvent(project_id=p.id, task_id=t.id, agent_id=a.id, action="handoff", note=note, created_at=now()))
    t.status, t.board_position = "verification", column_end(db, p.id, "verification")
    if job is not None:
        job.review_snapshot = snapshot(db, t)
    db.delete(db.get(Lease, t.id))


@router.post("/projects/{pid}/tasks/{tid}/execution/finish")
def finish_execution(pid: UUID, tid: UUID, body: FinishSpec, subject: str = Depends(identity)):
    with session_factory()() as db, db.begin():
        p, t, a, job, answer = finish_scope(db, pid, tid, body, subject)
        if answer is not None:
            return answer
        if body.outcome == "analysis":
            work_type = task_work_type(db, tid)
            if work_type is None or work_type.mode != "analysis":
                # Preserve actual analysis, release Hermes, await author-owned classification.
                stamp = now()
                if work_type is None:
                    work_type = TaskWorkType(task_id=tid, updated_by=subject, updated_at=stamp)
                    db.add(work_type)
                work_type.requested_mode, work_type.updated_by, work_type.updated_at = "analysis", subject, stamp
                note = "ANALYSIS PROVIDED — awaiting author work-type confirmation: " + body.note.strip()
                db.add(TaskComment(task_id=tid, author=subject, author_kind="agent", body=note,
                                   created_at=stamp, issue_state=None))
                db.add(AgentEvent(project_id=pid, task_id=tid, agent_id=a.id, action="classification_requested",
                                  note="Analysis provided; author classification required", created_at=stamp))
                db.delete(db.get(Lease, tid))
                return {"released": True, "outcome": "classification_required"}
            deliver(db, p, t, a, subject, "ANALYSIS: " + body.note.strip())
            return {"released": True, "outcome": body.outcome}
        target, branch = provider_target(db, job), job.receipt["branch"]
    verified = drift = None
    try:
        verified = provider_evidence(target, body.candidate_sha, branch, check_ci=body.recommendation == "merge_recommended")
    except ProviderContextChanged as exc:
        drift = exc.detail
    with session_factory()() as db, db.begin():
        # The lease, the instructions and the comments may have changed while Gitea answered.
        p, t, a, job, answer = finish_scope(db, pid, tid, body, subject)
        if answer is not None:
            return answer
        if verified is None:
            release_changed_claim(db, pid, tid, a, drift)
            return stale(db, job, a, drift)
        if body.recommendation == "merge_recommended" and not verified["ci"]:
            raise HTTPException(409, "Exact required CI is not independently confirmed")
        # PB-2102: say what this is. The executor ran the checks; this judgement comes from the worker itself, and a
        # person still approves the evidence and completes the card.
        own = "self-review by the worker that requested it" if job.requester_id == a.id else "review by another worker"
        note = (f"RECOMMENDATION {body.recommendation} ({own}, not an approval): execution {job.id}; "
                f"candidate {body.candidate_sha}. " + body.note.strip())
        job.reviewer_id, job.review_decision, job.reviewed_at = a.id, body.recommendation, now()
        deliver(db, p, t, a, subject, note, job)
        return {"released": True, "outcome": body.outcome}
