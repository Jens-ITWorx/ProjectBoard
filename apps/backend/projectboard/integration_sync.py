from datetime import datetime,timezone
from uuid import uuid4
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from .database import session_factory
from .integration_models import Integration,IntegrationEvent,SyncRun
from .native_adapters import fetch

def _synchronize(iid):
    with session_factory()() as db:
        i=db.get(Integration,iid)
        if i is None or not i.enabled:return {"accepted":0}
        source=i.source
    events=fetch(source,iid)
    now=datetime.now(timezone.utc)
    with session_factory()() as db,db.begin():
        i=db.scalar(select(Integration).where(Integration.id==iid).with_for_update())
        if i is None or not i.enabled:return {"accepted":0}
        count=0
        for e in events:
            stmt=insert(IntegrationEvent).values(id=uuid4(),integration_id=iid,external_id=e.external_id,kind=e.kind,payload=e.model_dump(),state="pending",attempts=0,received_at=now,next_attempt=now)
            count+=int(db.execute(stmt.on_conflict_do_nothing(index_elements=["integration_id","external_id"]).returning(IntegrationEvent.id)).scalar_one_or_none() is not None)
        return {"accepted":count}

def synchronize(iid):
    started=datetime.now(timezone.utc)
    state="failed";accepted=0
    try:
        result=_synchronize(iid)
        accepted=result["accepted"];state="success"
        return result
    finally:
        with session_factory()() as db,db.begin():
            if db.get(Integration,iid) is not None:
                db.add(SyncRun(integration_id=iid,started_at=started,finished_at=datetime.now(timezone.utc),state=state,accepted=accepted))

def synchronize_all(stop=None):
    import os,logging
    with session_factory()() as db:
        ids=list(db.scalars(select(Integration.id).where(Integration.enabled.is_(True))))
    for iid in ids:
        if stop is not None and stop.is_set():
            break
        if not os.getenv("PROJECTBOARD_INTEGRATION_"+iid.hex.upper()+"_URL"):continue
        try:synchronize(iid)
        except Exception:logging.warning("Integration synchronization failed: %s",iid)
