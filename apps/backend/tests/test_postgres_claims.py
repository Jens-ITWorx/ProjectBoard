import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine,inspect,select
from sqlalchemy.orm import sessionmaker
from fastapi import HTTPException
from projectboard import agent_routes
from projectboard.models import Workspace,Membership
from projectboard.core_models import Project,Task
from projectboard.agent_models import Agent,Lease
from projectboard.context_changes import ContextChange

@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"),reason="Dedicated PostgreSQL required")
def test_concurrent_claim_and_journal(monkeypatch):
    url=os.environ["TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL",url)
    root=Path(__file__).resolve().parents[1]
    config=Config(str(root/"alembic.ini"))
    config.set_main_option("script_location",str(root/"migrations"))
    engine=create_engine(url)
    assert not set(inspect(engine).get_table_names())-{"alembic_version"}
    factory=sessionmaker(bind=engine)
    monkeypatch.setattr(agent_routes,"session_factory",lambda:factory)
    try:
        command.upgrade(config,"head")
        with factory() as db,db.begin():
            w=Workspace(name="Concurrent")
            db.add(w);db.flush()
            p=Project(workspace_id=w.id,key="PB",name="Test",next_task_number=2)
            db.add(p);db.flush()
            t=Task(project_id=p.id,number=1,title="Task")
            db.add(t);db.flush()
            pid,tid=p.id,t.id
            for subject in ("agent-a","agent-b"):
                db.add(Membership(workspace_id=w.id,subject=subject,role="member"))
                db.add(Agent(workspace_id=w.id,subject=subject,permission="claim"))
        barrier=Barrier(2)
        def claim(subject):
            barrier.wait(timeout=10)
            try:
                agent_routes.lease(pid,tid,"claim",agent_routes.LeaseRequest(),subject)
                return 200
            except HTTPException as e:
                return e.status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(claim,("agent-a","agent-b")))==[200,409]
        with factory() as db:
            assert db.get(Lease,tid) is not None
            assert {"project","task","agent_event"} <= set(db.scalars(select(ContextChange.entity).where(ContextChange.project_id==pid)))
        from projectboard import reconcile
        from projectboard.repository_models import Repository,ProjectRepository
        from projectboard.webhook_models import WebhookDelivery
        from projectboard.activity_models import RepositoryActivity
        from datetime import datetime, timedelta, timezone
        from types import SimpleNamespace
        with factory() as db,db.begin():
            p=db.get(Project,pid)
            repo=Repository(workspace_id=p.workspace_id,provider="gitea",instance="https://git.example",external_id="1",full_name="owner/repo",default_branch="main",private=True)
            db.add(repo);db.flush()
            rid=repo.id
            db.add(ProjectRepository(project_id=pid,repository_id=rid))
            db.add(WebhookDelivery(repository_id=rid,delivery_id="delivery-1",event="push"))
        monkeypatch.setattr(reconcile,"session_factory",lambda:factory)
        monkeypatch.setattr(reconcile,"GiteaProvider",lambda:SimpleNamespace(base="https://git.example",token="fixture"))
        monkeypatch.delenv("GITHUB_TOKEN",raising=False)
        def failed(*args, **kwargs):
            raise ValueError("temporary failure")
        monkeypatch.setattr(reconcile,"fetch_metadata",failed)
        now=datetime.now(timezone.utc)
        reconcile.reconcile_once(now=now)
        with factory() as db:
            assert not db.get(WebhookDelivery,(rid,"delivery-1")).processed
        monkeypatch.setattr(reconcile,"fetch_metadata",lambda provider,name,kind,page,**kwargs: [{"sha":"abc","commit":{"message":"PB-0001 fix"}}] if kind=="commits" else [])
        assert not reconcile.reconcile_once(now=now)
        reconcile.reconcile_once(now=now+timedelta(minutes=5))
        with factory() as db:
            assert db.get(WebhookDelivery,(rid,"delivery-1")).processed
            assert len(list(db.scalars(select(RepositoryActivity).where(RepositoryActivity.repository_id==rid))))==1
            assert "repository_activity" in set(db.scalars(select(ContextChange.entity).where(ContextChange.project_id==pid)))
        from projectboard import integration_sync,integration_worker
        from projectboard.integration_models import Integration,IntegrationEvent
        from projectboard.integration_routes import EventInput
        with factory() as db,db.begin():
            i=Integration(project_id=pid,source="repopulse",enabled=True)
            db.add(i);db.flush();iid=i.id
        monkeypatch.setattr(integration_sync,"session_factory",lambda:factory)
        monkeypatch.setattr(integration_worker,"session_factory",lambda:factory)
        finding = EventInput(external_id="finding-1", kind="finding", title="Test finding")
        def poll(*args, packed):
            assert packed
            result = integration_sync.PackedPoll()
            result.append_encoded(finding.model_dump_json().encode())
            result.append_encoded(finding.model_copy(update={"title": "duplicate"}).model_dump_json().encode())
            return result
        monkeypatch.setattr(integration_sync, "fetch", poll)
        assert integration_sync.synchronize(iid)["accepted"]==1
        assert integration_sync.synchronize(iid)["accepted"]==0
        assert integration_worker.process_one()
        assert not integration_worker.process_one()
        with factory() as db:
            event=db.scalar(select(IntegrationEvent).where(IntegrationEvent.integration_id==iid))
            assert event.state=="processed" and event.attempts==1
            assert event.payload == finding.model_dump()
            assert "ecosystem_event" in set(db.scalars(select(ContextChange.entity).where(ContextChange.project_id==pid)))
        # Invalid last segment must roll back all earlier inserts.
        from sqlalchemy.exc import DBAPIError
        now = datetime.now(timezone.utc)
        block = integration_sync.PackedPoll()
        try:
            for n in range(512):
                block.append_encoded(finding.model_copy(update={"external_id": str(n)}).model_dump_json().encode())
            block.append_encoded(b"invalid")
            with pytest.raises(DBAPIError):
                integration_sync._publish(factory, iid, "repopulse", now, block)
        finally:
            block.close()
        with factory.begin() as db:
            assert len(list(db.scalars(select(IntegrationEvent.id)))) == 1
            for n in range(3):
                db.add(IntegrationEvent(integration_id=iid, external_id=f"batch-{n}", kind="finding",
                       payload={"order": n}, received_at=now, next_attempt=now+timedelta(seconds=n-10)))
        with monkeypatch.context() as patch:
            patch.setattr(integration_worker, "_deliver", lambda *args: pytest.fail("unexpected fallback"))
            assert integration_worker.process_batch() == 3
        with factory() as db:
            records = db.scalars(select(ContextChange.record).where(
                ContextChange.project_id == pid, ContextChange.entity == "ecosystem_event").order_by(ContextChange.seq))
            assert [r["payload"]["order"] for r in records if "order" in r["payload"]] == [0, 1, 2]
        from projectboard.integration_models import SyncRun
        from projectboard import integration_routes
        from projectboard.main import app
        from starlette.testclient import TestClient
        import hashlib,hmac,json
        monkeypatch.setattr(integration_routes,"session_factory",lambda:factory)
        secret="test-secret-"+"x"*32
        monkeypatch.setenv("PROJECTBOARD_INTEGRATION_SECRET_"+iid.hex.upper(),secret)
        raw=json.dumps({"external_id":"signed-1","kind":"finding","title":"Signed finding"}).encode()
        signature=hmac.new(secret.encode(),str(iid).encode()+b"."+raw,hashlib.sha256).hexdigest()
        c=TestClient(app)
        url=f"/api/v1/integrations/{iid}/events"
        assert c.post(url,content=raw).status_code==401
        headers={"X-ProjectBoard-Signature":signature}
        assert c.post(url,content=raw,headers=headers).json()["duplicate"] is False
        assert c.post(url,content=raw,headers=headers).json()["duplicate"] is True
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(lambda _:integration_worker.process_one(),range(2)))==[False,True]
        with factory() as db:
            assert len(list(db.scalars(select(SyncRun).where(SyncRun.integration_id==iid))))==2
        from datetime import datetime,timezone,timedelta
        with factory() as db,db.begin():
            p=db.get(Project,pid);p.status="archived"
            db.add(Membership(workspace_id=p.workspace_id,subject="operator",role="owner"))
        raw=json.dumps({"external_id":"retry-1","kind":"finding","title":"Retry"}).encode()
        signature=hmac.new(secret.encode(),str(iid).encode()+b"."+raw,hashlib.sha256).hexdigest()
        assert c.post(url,content=raw,headers={"X-ProjectBoard-Signature":signature}).status_code==202
        for attempt in range(1,6):
            assert integration_worker.process_one()
            with factory() as db,db.begin():
                e=db.scalar(select(IntegrationEvent).where(IntegrationEvent.integration_id==iid,IntegrationEvent.external_id=="retry-1"))
                assert e.attempts==attempt
                assert e.state==("failed" if attempt==5 else "retry")
                assert e.next_attempt>datetime.now(timezone.utc)
                e.next_attempt=datetime.now(timezone.utc)-timedelta(seconds=1)
                eid=e.id
        with factory() as db,db.begin():
            db.get(Project,pid).status="active"
        assert integration_routes.replay(pid,eid,"operator")["state"]=="pending"
        assert integration_worker.process_one()
        with factory() as db:
            assert db.get(IntegrationEvent,eid).state=="processed"
        from datetime import date
        from projectboard import recurring
        from projectboard.planning_models import RecurringSchedule, TaskTemplate
        monkeypatch.setattr(recurring, "session_factory", lambda: factory)
        with factory() as db, db.begin():
            project = db.get(Project, pid)
            template = TaskTemplate(workspace_id=project.workspace_id, name="Recovery", tasks=[{"title": "Repeat restore"}])
            db.add(template)
            db.flush()
            schedule = RecurringSchedule(project_id=pid, template_id=template.id, interval_days=7, next_due=date(2026, 12, 1))
            db.add(schedule)
            db.flush()
            schedule_id = schedule.id
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = pool.map(lambda _: recurring.process_one(date(2026, 12, 1)), range(2))
            assert sorted(outcomes) == [False, True]
        with factory() as db:
            assert db.get(RecurringSchedule, schedule_id).next_due == date(2026, 12, 8)
            assert len(list(db.scalars(select(Task.id).where(Task.project_id == pid, Task.title == "Repeat restore")))) == 1

        # PB-2101: taking an agent's access away waits for the projects it works in before it touches the agent. A claim
        # or heartbeat holds the project and then asks for the agent; the other order would be a deadlock.
        import time
        from uuid import uuid4
        from sqlalchemy import text
        with factory() as db, db.begin():
            wid = db.get(Project, pid).workspace_id
            db.add(Membership(workspace_id=wid, subject="boss", role="owner"))
            worker = Agent(workspace_id=wid, subject="agent-c", permission="claim")
            held = Task(project_id=pid, number=900, title="Held")
            db.add_all([worker, held])
            db.flush()
            db.add(Lease(task_id=held.id, agent_id=worker.id, token=uuid4(), expires_at=datetime.now(timezone.utc) + timedelta(minutes=5)))
            worker_id, held_id = worker.id, held.id
        with ThreadPoolExecutor(max_workers=1) as pool:
            with factory() as db, db.begin():
                db.scalar(select(Project).where(Project.id == pid).with_for_update())
                body = agent_routes.Registration(subject="agent-c", permission="disabled")
                revoked = pool.submit(agent_routes.register, wid, body, "boss")
                for _ in range(100):
                    if db.scalar(text("SELECT count(*) FROM pg_locks WHERE NOT granted")):
                        break
                    time.sleep(0.05)
                else:
                    raise AssertionError("The registration should wait for the project")
                db.execute(text("SET LOCAL lock_timeout = '3s'"))
                assert db.scalar(select(Agent.permission).where(Agent.id == worker_id).with_for_update()) == "claim"
            assert revoked.result(timeout=10)["permission"] == "disabled"
        with factory() as db:
            assert db.get(Lease, held_id) is None
    finally:
        command.downgrade(config,"base")
        engine.dispose()
