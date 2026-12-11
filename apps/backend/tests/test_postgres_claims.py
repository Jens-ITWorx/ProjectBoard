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
        monkeypatch.setattr(reconcile,"GiteaProvider",lambda:SimpleNamespace(base="https://git.example"))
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
        monkeypatch.setattr(integration_sync,"fetch",lambda *args:[EventInput(external_id="finding-1",kind="finding",title="Test finding")])
        assert integration_sync.synchronize(iid)["accepted"]==1
        assert integration_sync.synchronize(iid)["accepted"]==0
        assert integration_worker.process_one()
        assert not integration_worker.process_one()
        with factory() as db:
            event=db.scalar(select(IntegrationEvent).where(IntegrationEvent.integration_id==iid))
            assert event.state=="processed" and event.attempts==1
            assert "ecosystem_event" in set(db.scalars(select(ContextChange.entity).where(ContextChange.project_id==pid)))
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
    finally:
        command.downgrade(config,"base")
        engine.dispose()
