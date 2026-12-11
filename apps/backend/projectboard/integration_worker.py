import time,logging,signal
from threading import Event
from datetime import datetime,timezone,timedelta
from sqlalchemy import select,text
from .database import session_factory
from .worker_health import heartbeat
from .integration_models import Integration,IntegrationEvent
from .core_models import Project
from .context_changes import ContextChange

log=logging.getLogger(__name__)
def process_one():
    now=datetime.now(timezone.utc)
    with session_factory()() as db,db.begin():
        e=db.scalar(select(IntegrationEvent).join(Integration).where(Integration.enabled.is_(True),IntegrationEvent.state.in_(["pending","retry"]),IntegrationEvent.next_attempt<=now).order_by(IntegrationEvent.next_attempt,IntegrationEvent.id).limit(1).with_for_update(of=IntegrationEvent,skip_locked=True))
        if e is None:return False
        i=db.get(Integration,e.integration_id)
        e.attempts+=1
        try:
            with db.begin_nested():
                p=db.get(Project,i.project_id)
                if p is None or p.status=="archived":raise ValueError("Project unavailable")
                db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:pid,0))"),{"pid":str(p.id)})
                db.add(ContextChange(project_id=p.id,entity="ecosystem_event",operation="INSERT",record={"id":str(e.id),"source":i.source,"kind":e.kind,"payload":e.payload}))
                db.flush()
            e.state="processed";e.error=None
        except Exception:
            e.state="failed" if e.attempts>=5 else "retry"
            e.error="Event processing failed"
            e.next_attempt=now+timedelta(seconds=min(3600,30*2**e.attempts))
        return True

def main():
    logging.basicConfig(level=logging.INFO)
    from .integration_sync import synchronize_all
    from .recurring import process_one as run_recurring
    last_sync = -300
    last_recurrence = -60
    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    while not stop.is_set():
        try:
            if time.monotonic() - last_sync >= 300:
                synchronize_all(stop)
                last_sync = time.monotonic()
            if stop.is_set():
                break
            worked = process_one()
            if time.monotonic() - last_recurrence >= 60:
                for _ in range(10):
                    if stop.is_set() or not run_recurring():
                        break
                last_recurrence = time.monotonic()
            heartbeat("integration")
            if not worked:
                stop.wait(5)
        except Exception:
            log.error("Integration worker unavailable")
            stop.wait(10)


if __name__ == "__main__":
    main()
