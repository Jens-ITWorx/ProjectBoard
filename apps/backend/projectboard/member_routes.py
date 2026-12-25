"""PB-1402: members, roles and invitations, managed in the app instead of with SQL.

Rules
- Owners and admins manage members; agents never do (require_human).
- Only an owner may grant the owner role, or change or remove another owner.
- A workspace always keeps at least one owner. The workspace row is locked while roles change, so two owners
  demoting each other at the same time cannot leave it without one.
- Anyone may leave a workspace (remove their own membership), except its last owner.
- Invitations are one-time links. Only a SHA-256 of the token is stored; the token travels in request bodies
  (never in a URL the server sees) and is shown once to the person who created it.
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import responses as out
from . import request_context
from .agent_models import Agent
from .auth import identity, is_delegated
from .core import READ
from .database import session_factory
from .models import Invitation, Membership, Workspace
from .workspaces import require_human, require_membership

router = APIRouter(prefix="/api/v1")
Role = Literal["owner", "admin", "member", "viewer"]
MANAGERS = {"owner", "admin"}


class MemberInput(BaseModel):
    subject: str = Field(min_length=1, max_length=255)
    role: Role = "member"


class RoleInput(BaseModel):
    role: Role


class InvitationInput(BaseModel):
    role: Role = "member"
    label: str = Field(default="", max_length=200, description="Who the invitation is for, so it can be recognised in the list")
    days: int = Field(default=7, ge=1, le=30)


class InvitationOut(BaseModel):
    id: UUID
    role: str
    label: str
    created_by: str
    created_at: datetime
    expires_at: datetime
    expired: bool


class CreatedInvitation(InvitationOut):
    token: str


class TokenInput(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class InvitationPreview(BaseModel):
    workspace: str
    role: str
    label: str
    expires_at: datetime
    member: bool


class Accepted(BaseModel):
    workspace_id: UUID
    role: str


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _manager(db, wid: UUID, subject: str) -> Membership:
    me = require_membership(db, wid, subject, MANAGERS)
    require_human(db, wid, subject)
    return me


def _grantable(me: Membership, role: str):
    if role == "owner" and me.role != "owner":
        raise HTTPException(403, "Only an owner can make someone an owner")


def _lock(db, wid: UUID):
    db.scalar(select(Workspace).where(Workspace.id == wid).with_for_update())


def _last_owner(db, wid: UUID, subject: str) -> bool:
    """Whether the workspace has no other person as owner. An agent or a delegated client cannot manage anything, so it
    does not count, and taking the role away from one never leaves the workspace without an owner."""
    registered = select(Agent.id).where(Agent.workspace_id == wid, Agent.subject == Membership.subject).exists()
    owners = db.scalars(select(Membership.subject).where(Membership.workspace_id == wid, Membership.role == "owner", ~registered))
    return [owner for owner in owners if not is_delegated(owner)] == [subject]


def _target(db, wid: UUID, subject: str) -> Membership:
    member = db.scalar(select(Membership).where(Membership.workspace_id == wid, Membership.subject == subject))
    if member is None:
        raise HTTPException(404, "Member not found")
    return member


def _out(i: Invitation, now: datetime) -> dict:
    return {"id": i.id, "role": i.role, "label": i.label, "created_by": i.created_by, "created_at": _aware(i.created_at),
            "expires_at": _aware(i.expires_at), "expired": _aware(i.expires_at) <= now}


@router.post("/workspaces/{wid}/members", status_code=201, responses=out.returns(out.MemberRole, 201))
def add_member(wid: UUID, body: MemberInput, subject: str = Depends(identity)):
    """Add someone whose OIDC subject is known (for example an agent's service account)."""
    with session_factory()() as db, db.begin():
        me = _manager(db, wid, subject)
        _grantable(me, body.role)
        _lock(db, wid)
        who = body.subject.strip()
        if db.scalar(select(Membership.id).where(Membership.workspace_id == wid, Membership.subject == who)):
            raise HTTPException(409, "Already a member")
        db.add(Membership(workspace_id=wid, subject=who, role=body.role))
        return {"subject": who, "role": body.role}


@router.put("/workspaces/{wid}/members/{member:path}", responses=out.returns(out.MemberRole))
def change_role(wid: UUID, member: str, body: RoleInput, subject: str = Depends(identity)):
    with session_factory()() as db, db.begin():
        me = _manager(db, wid, subject)
        _lock(db, wid)
        target = _target(db, wid, member)
        if target.role == body.role:
            return {"subject": target.subject, "role": target.role}
        if "owner" in (target.role, body.role):
            _grantable(me, "owner")
        if target.role == "owner" and _last_owner(db, wid, target.subject):
            raise HTTPException(409, "A workspace needs at least one owner")
        target.role = body.role
        return {"subject": target.subject, "role": target.role}


@router.delete("/workspaces/{wid}/members/{member:path}", status_code=204)
def remove_member(wid: UUID, member: str, subject: str = Depends(identity)):
    with session_factory()() as db, db.begin():
        if member == subject:  # leaving is allowed for every role
            require_membership(db, wid, subject, READ)
        else:
            me = _manager(db, wid, subject)
        _lock(db, wid)
        target = _target(db, wid, member)
        if target.role == "owner":
            if member != subject:
                _grantable(me, "owner")
            if _last_owner(db, wid, target.subject):
                raise HTTPException(409, "A workspace needs at least one owner")
        db.delete(target)


@router.get("/workspaces/{wid}/invitations", response_model=list[InvitationOut])
def invitations(wid: UUID, subject: str = Depends(identity)):
    """Open invitations (not yet used), newest first; expired ones stay listed until removed."""
    with session_factory()() as db:
        _manager(db, wid, subject)
        now = datetime.now(timezone.utc)
        rows = db.scalars(select(Invitation).where(Invitation.workspace_id == wid, Invitation.accepted_by.is_(None)).order_by(Invitation.created_at.desc()))
        return [_out(i, now) for i in rows]


@router.post("/workspaces/{wid}/invitations", response_model=CreatedInvitation, status_code=201)
def invite(wid: UUID, body: InvitationInput, subject: str = Depends(identity)):
    with session_factory()() as db, db.begin():
        me = _manager(db, wid, subject)
        _grantable(me, body.role)
        token = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        i = Invitation(workspace_id=wid, role=body.role, label=body.label.strip(), token_hash=_hash(token), created_by=subject,
                       created_at=now, expires_at=now + timedelta(days=body.days))
        db.add(i)
        db.flush()
        return {**_out(i, now), "token": token}


@router.delete("/workspaces/{wid}/invitations/{invitation_id}", status_code=204)
def revoke(wid: UUID, invitation_id: UUID, subject: str = Depends(identity)):
    with session_factory()() as db, db.begin():
        _manager(db, wid, subject)
        i = db.scalar(select(Invitation).where(Invitation.id == invitation_id, Invitation.workspace_id == wid, Invitation.accepted_by.is_(None)))
        if i is None:
            raise HTTPException(404, "Invitation not found")
        db.delete(i)


def _open(db, token: str, lock: bool = False) -> Invitation:
    query = select(Invitation).where(Invitation.token_hash == _hash(token))
    i = db.scalar(query.with_for_update() if lock else query)
    # One answer for unknown, used and expired links, so a link reveals nothing once it is no longer valid.
    if i is None or i.accepted_by is not None or _aware(i.expires_at) <= datetime.now(timezone.utc):
        raise HTTPException(404, "This invitation is no longer valid")
    return i


@router.post("/invitations/preview", response_model=InvitationPreview)
def preview(body: TokenInput, subject: str = Depends(identity)):
    """What accepting would do: which workspace, which role, and whether the caller is already a member."""
    with session_factory()() as db:
        i = _open(db, body.token)
        name = db.scalar(select(Workspace.name).where(Workspace.id == i.workspace_id))
        member = db.scalar(select(Membership.id).where(Membership.workspace_id == i.workspace_id, Membership.subject == subject)) is not None
        return {"workspace": name, "role": i.role, "label": i.label, "expires_at": _aware(i.expires_at), "member": member}


@router.post("/invitations/accept", response_model=Accepted)
def accept(body: TokenInput, subject: str = Depends(identity)):
    """Bind the invitation to the signed-in person. An existing member keeps their role; the link is used up either way."""
    with session_factory()() as db, db.begin():
        i = _open(db, body.token, lock=True)
        i.accepted_by, i.accepted_at = subject, datetime.now(timezone.utc)
        existing = db.scalar(select(Membership).where(Membership.workspace_id == i.workspace_id, Membership.subject == subject))
        if existing is not None:
            return {"workspace_id": i.workspace_id, "role": existing.role}
        db.add(Membership(workspace_id=i.workspace_id, subject=subject, role=i.role, display_name=request_context.current().get("name")))
        return {"workspace_id": i.workspace_id, "role": i.role}
