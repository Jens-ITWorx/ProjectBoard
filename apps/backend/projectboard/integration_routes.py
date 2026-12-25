import hashlib,hmac,os
from datetime import datetime,timezone
from uuid import UUID,uuid4
from typing import Literal
from fastapi import APIRouter,Depends,HTTPException,Query,Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel,ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from . import responses as out
from .auth import identity
from .database import session_factory
from .core import get_project,READ,WRITE
from .workspaces import require_human,require_membership
from .worker_inputs import EventInput
from .integration_models import Integration,IntegrationEvent

router=APIRouter(prefix="/api/v1")
Source=Literal["repopulse","projectbrain","servicemap","modelforge"]
KINDS={"repopulse":{"finding"},"projectbrain":{"execution","evidence"},"servicemap":{"incident","availability"},"modelforge":{"model_status","execution"}}
class Config(BaseModel):
    enabled:bool=True
@router.put("/projects/{pid}/integrations/{source}", responses=out.returns(out.IntegrationOut))
def configure(pid:UUID,source:Source,body:Config,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        require_human(db,p.workspace_id,subject)
        require_membership(db,p.workspace_id,subject,{"owner","admin"})
        if p.status=="archived": raise HTTPException(409,"Project archived")
        i=db.scalar(select(Integration).where(Integration.project_id==pid,Integration.source==source))
        if i is None: i=Integration(project_id=pid,source=source);db.add(i)
        i.enabled=body.enabled;db.flush()
        return {"id":i.id,"source":i.source,"enabled":i.enabled}

@router.get("/projects/{pid}/integrations", responses=out.returns(list[out.IntegrationOut]))
def integrations(pid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db:
        get_project(db,pid,subject,READ)
        return [{"id":i.id,"source":i.source,"enabled":i.enabled} for i in db.scalars(select(Integration).where(Integration.project_id==pid))]

def enabled_source(iid):
    with session_factory()() as db:
        i=db.get(Integration,iid)
        if i is None or not i.enabled: raise HTTPException(404,"Integration unavailable")
        return i.source


def store_event(iid,event):
    """Queue a verified event once; returns whether it was already known."""
    now=datetime.now(timezone.utc)
    with session_factory()() as db,db.begin():
        i=db.scalar(select(Integration).where(Integration.id==iid).with_for_update())
        if i is None or not i.enabled: raise HTTPException(404,"Integration unavailable")
        stmt=insert(IntegrationEvent).values(id=uuid4(),integration_id=iid,external_id=event.external_id,kind=event.kind,payload=event.model_dump(),state="pending",attempts=0,received_at=now,next_attempt=now)
        return db.execute(stmt.on_conflict_do_nothing(index_elements=["integration_id","external_id"]).returning(IntegrationEvent.id)).scalar_one_or_none() is None


@router.post("/integrations/{iid}/events",status_code=202, responses=out.returns(out.EventAccepted, 202))
async def ingest(iid:UUID,request:Request):
    # Database calls block, so they run in a worker thread and never hold up the event loop.
    source=await run_in_threadpool(enabled_source,iid)
    secret=os.getenv("PROJECTBOARD_INTEGRATION_SECRET_"+iid.hex.upper())
    if not secret or len(secret)<32: raise HTTPException(503,"Integration secret unavailable")
    raw=bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw)>65536: raise HTTPException(413,"Event too large")
    expected=hmac.new(secret.encode(),str(iid).encode()+b"."+raw,hashlib.sha256).hexdigest()
    previous=os.getenv("PROJECTBOARD_INTEGRATION_PREVIOUS_SECRET_"+iid.hex.upper())
    signatures=[expected]
    expiry=os.getenv("PROJECTBOARD_INTEGRATION_PREVIOUS_SECRET_EXPIRES_"+iid.hex.upper(),"")
    try:
        expires=datetime.fromisoformat(expiry)
        previous_valid=expires.tzinfo is not None and expires>datetime.now(timezone.utc)
    except ValueError:
        previous_valid=False
    if previous and len(previous)>=32 and previous_valid:
        signatures.append(hmac.new(previous.encode(),str(iid).encode()+b"."+raw,hashlib.sha256).hexdigest())
    # Compare bytes: compare_digest raises on a str with characters outside ASCII, which a sender controls.
    given=request.headers.get("X-ProjectBoard-Signature","").encode("latin-1","replace")
    if not any(hmac.compare_digest(sig.encode(),given) for sig in signatures): raise HTTPException(401,"Invalid signature")
    try: event=EventInput.model_validate_json(raw)
    except ValidationError: raise HTTPException(422,"Invalid event") from None
    if event.kind not in KINDS[source]: raise HTTPException(422,"Unsupported event kind")
    return {"accepted":True,"duplicate":await run_in_threadpool(store_event,iid,event)}

@router.get("/projects/{pid}/integration-events", responses=out.returns(out.IntegrationEventPage))
def history(pid:UUID,subject:str=Depends(identity),offset:int=0,limit:int=Query(100,ge=1,le=100)):
    with session_factory()() as db:
        p=get_project(db,pid,subject,READ)
        offset=max(0,offset)
        rows=db.execute(select(IntegrationEvent,Integration.source).join(Integration).where(Integration.project_id==pid).order_by(IntegrationEvent.received_at.desc(),IntegrationEvent.id).offset(offset).limit(limit+1)).all()
        # PB-1302: tasks created from proposals by key, not by id.
        from .core_models import Task
        accepted={str(e.payload.get("accepted_task_id")) for e,_ in rows[:limit] if isinstance(e.payload,dict) and e.payload.get("accepted_task_id")}
        tasks={str(t.id):{"id":t.id,"key":f"{p.key}-{t.number:04d}","title":t.title} for t in db.scalars(select(Task).where(Task.project_id==pid,Task.id.in_([UUID(v) for v in accepted])))} if accepted else {}
        return {"events":[{"id":e.id,"source":source,"kind":e.kind,"payload":e.payload,"state":e.state,"attempts":e.attempts,"received_at":e.received_at,"error":e.error,
                           "accepted_task":tasks.get(str(e.payload.get("accepted_task_id"))) if isinstance(e.payload,dict) else None} for e,source in rows[:limit]],
                "has_more":len(rows)>limit,"next_offset":offset+limit if len(rows)>limit else None}

@router.post("/projects/{pid}/integrations/{iid}/sync", responses=out.returns(out.SyncAccepted))
def sync(pid:UUID,iid:UUID,subject:str=Depends(identity)):
    from .integration_sync import PollBusy, synchronize
    with session_factory()() as db:
        p=get_project(db,pid,subject,WRITE)
        require_human(db,p.workspace_id,subject)
        require_membership(db,p.workspace_id,subject,{"owner","admin"})
        i=db.scalar(select(Integration).where(Integration.id==iid,Integration.project_id==pid,Integration.enabled.is_(True)))
        if i is None or p.status=="archived": raise HTTPException(404,"Integration unavailable")
    try:return synchronize(iid)
    except PollBusy:raise HTTPException(409,"Synchronization already in progress") from None
    except Exception:raise HTTPException(502,"Synchronization failed") from None

@router.post("/projects/{pid}/integration-events/{eid}/replay", responses=out.returns(out.EventState))
def replay(pid:UUID,eid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        require_human(db,p.workspace_id,subject)
        require_membership(db,p.workspace_id,subject,{"owner","admin"})
        e=db.scalar(select(IntegrationEvent).join(Integration).where(IntegrationEvent.id==eid,Integration.project_id==pid,Integration.enabled.is_(True)).with_for_update(of=IntegrationEvent))
        if e is None: raise HTTPException(404,"Event unavailable")
        if e.state!="failed" or p.status=="archived": raise HTTPException(409,"Only failed events may be replayed")
        e.state="pending";e.attempts=0;e.error=None;e.next_attempt=datetime.now(timezone.utc)
        return {"id":e.id,"state":e.state}

@router.get("/projects/{pid}/integration-health", responses=out.returns(list[out.IntegrationHealth]))
def health(pid:UUID,subject:str=Depends(identity)):
    from sqlalchemy import func
    from .integration_models import SyncRun,stale_after
    from .native_adapters import native_settings

    stale = datetime.now(timezone.utc)-stale_after()
    with session_factory()() as db:
        get_project(db,pid,subject,READ)
        result = []
        for integration in db.scalars(select(Integration).where(Integration.project_id==pid).order_by(Integration.source)):
            try:
                native_settings(integration.source, integration.id)
            except (KeyError, ValueError):
                native = False
            else:
                native = True
            signed = len(os.getenv("PROJECTBOARD_INTEGRATION_SECRET_"+integration.id.hex.upper(),"")) >= 32
            last_sync = db.scalar(select(SyncRun).where(SyncRun.integration_id==integration.id)
                                  .order_by(SyncRun.started_at.desc(),SyncRun.id).limit(1))
            counts = dict(db.execute(select(IntegrationEvent.state,func.count())
                                     .where(IntegrationEvent.integration_id==integration.id)
                                     .group_by(IntegrationEvent.state)).all())
            received = db.scalar(select(func.max(IntegrationEvent.received_at)).where(IntegrationEvent.integration_id==integration.id))
            # PB-2104: the workers hold the provider settings, not this API, so what was observed outweighs its environment.
            native = native or last_sync is not None
            signed = signed or (received is not None and last_sync is None)
            started = last_sync.started_at if last_sync else None
            if started is not None and started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            overdue = integration.enabled and started is not None and started < stale
            if not integration.enabled:
                state = "disabled"
            elif not (native or signed):
                state = "needs_configuration"
            elif overdue or (native and last_sync and last_sync.state=="failed") or counts.get("failed"):
                state = "attention"
            elif (native and last_sync and last_sync.state=="success") or (signed and counts.get("processed")):
                state = "observed"
            else:
                state = "waiting"
            result.append({"id":integration.id,"source":integration.source,"enabled":integration.enabled,
                           "native_configured":native,"signed_ingestion_configured":signed,"state":state,"overdue":overdue,
                           "counts":counts,"last_received":received,
                           "last_sync": {"state":last_sync.state,"finished_at":last_sync.finished_at,"accepted":last_sync.accepted} if last_sync else None})
        return result

@router.post("/projects/{pid}/integration-events/{eid}/accept-proposal",status_code=201, responses=out.returns(out.TaskFull, 201))
def accept_proposal(pid:UUID,eid:UUID,subject:str=Depends(identity)):
    from .core_models import Task
    from .core import task_data
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        require_human(db,p.workspace_id,subject)
        require_membership(db,p.workspace_id,subject,{"owner","admin"})
        e=db.scalar(select(IntegrationEvent).join(Integration).where(IntegrationEvent.id==eid,Integration.project_id==pid).with_for_update(of=IntegrationEvent))
        if e is None:raise HTTPException(404,"Event unavailable")
        if p.status=="archived" or e.state!="processed" or e.kind not in {"finding","incident"}:raise HTTPException(409,"Proposal unavailable")
        if e.payload.get("accepted_task_id"):raise HTTPException(409,"Proposal already accepted")
        t=Task(project_id=pid,number=p.next_task_number,title=e.payload["title"],description=e.payload.get("summary",""),status="inbox",priority="normal")
        p.next_task_number+=1
        db.add(t);db.flush()
        e.payload={**e.payload,"accepted_task_id":str(t.id),"accepted_by":subject}
        return task_data(t,p)

@router.get("/projects/{pid}/integration-sync-history", responses=out.returns(out.SyncHistory))
def sync_history(pid:UUID,subject:str=Depends(identity),offset:int=0):
    from .integration_models import SyncRun
    with session_factory()() as db:
        get_project(db,pid,subject,READ)
        rows=db.execute(select(SyncRun,Integration.source).join(Integration).where(Integration.project_id==pid).order_by(SyncRun.started_at.desc(),SyncRun.id).offset(max(0,offset)).limit(101)).all()
        return {"runs":[{"id":r.id,"source":source,"started_at":r.started_at,"finished_at":r.finished_at,"state":r.state,"accepted":r.accepted} for r,source in rows[:100]],"has_more":len(rows)>100}
