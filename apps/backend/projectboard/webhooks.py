import os,hmac,hashlib,json
from fastapi import APIRouter,Request,HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select, update, func
from sqlalchemy.dialects.postgresql import insert
from . import responses as out
from .database import session_factory
from .repository_models import Repository
from .webhook_models import WebhookDelivery
from .issue_sync import mark_due

router=APIRouter(prefix="/api/v1/webhooks")

@router.post("/gitea",status_code=202, responses=out.returns(out.AcceptedOut, 202))
async def gitea(request:Request):
    secret=os.getenv("GITEA_WEBHOOK_SECRET")
    if not secret: raise HTTPException(503,"Webhook not configured")
    body=bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body)>1048576: raise HTTPException(413,"Payload too large")
    # Compare bytes: compare_digest raises on a str with characters outside ASCII, which a sender controls.
    signature=request.headers.get("X-Gitea-Signature","").encode("latin-1","replace")
    expected=hmac.new(secret.encode(),body,hashlib.sha256).hexdigest().encode()
    if not hmac.compare_digest(signature,expected): raise HTTPException(401,"Invalid signature")
    delivery=request.headers.get("X-Gitea-Delivery","")
    event=request.headers.get("X-Gitea-Event","")
    if not delivery or len(delivery)>100 or not event or len(event)>100: raise HTTPException(400,"Invalid delivery")
    try:
        payload=json.loads(body)
        external_id=str(payload["repository"]["id"])
    except (ValueError,KeyError,TypeError): raise HTTPException(422,"Invalid payload") from None
    # The database work blocks, so it runs in a worker thread and never holds up the event loop.
    await run_in_threadpool(record,external_id,delivery,event)
    return {"accepted":True}


def record(external_id,delivery,event):
    """Store one delivery per matching repository and mark the affected sync as due."""
    with session_factory()() as db,db.begin():
        ids=list(db.scalars(select(Repository.id).where(Repository.provider=="gitea",Repository.instance==os.getenv("GITEA_BASE_URL","").rstrip("/"),Repository.external_id==external_id)))
        if ids:
            stmt = insert(WebhookDelivery).values([
                dict(repository_id=rid, delivery_id=delivery, event=event) for rid in ids
            ]).on_conflict_do_nothing(index_elements=["repository_id", "delivery_id"])
            fresh = list(db.scalars(stmt.returning(WebhookDelivery.repository_id)))
            changed = 0
            if fresh and event in ("issues", "issue_comment"):
                changed = mark_due(db, fresh)
            elif fresh and event in ("push", "pull_request", "release"):
                # Re-read trusted metadata, never apply webhook fields directly.
                changed = db.execute(update(Repository).where(Repository.id.in_(fresh),
                           Repository.sync_after > func.now()).values(sync_after=func.now())).rowcount
            if changed and db.get_bind().dialect.name == "postgresql":
                # PostgreSQL delivers only on commit. No IDs or payload on the channel.
                db.execute(select(func.pg_notify("pb_repository_ready", "")))
