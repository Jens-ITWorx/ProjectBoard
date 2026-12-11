from uuid import uuid4
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from projectboard.database import Base
from projectboard.models import Workspace, Membership
from projectboard.workspaces import require_membership

def test_membership_isolation():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        workspace = Workspace(name="Test")
        db.add(workspace)
        db.flush()
        db.add(Membership(workspace_id=workspace.id, subject="alice", role="owner"))
        db.flush()
        assert require_membership(db, workspace.id, "alice", {"owner"}).role == "owner"
        for wid, subject, roles in [(workspace.id,"bob",{"owner"}),(uuid4(),"alice",{"owner"}),(workspace.id,"alice",{"viewer"})]:
            with pytest.raises(HTTPException) as exc:
                require_membership(db,wid,subject,roles)
            assert exc.value.status_code == 403
