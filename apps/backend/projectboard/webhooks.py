import os,hmac,hashlib,json
from fastapi import APIRouter,Request,HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from .database import session_factory
from .repository_models import Repository
from .webhook_models import WebhookDelivery
from .issue_sync import mark_due

router=APIRouter(prefix="/api/v1/webhooks")

@router.post("/gitea",status_code=202)
async def gitea(request:Request):
    secret=os.getenv("GITEA_WEBHOOK_SECRET")
    if not secret: raise HTTPException(503,"Webhook not configured")
    body=bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body)>1048576: raise HTTPException(413,"Payload too large")
    signature=request.headers.get("X-Gitea-Signature","")
    expected=hmac.new(secret.encode(),body,hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature,expected): raise HTTPException(401,"Invalid signature")
    delivery=request.headers.get("X-Gitea-Delivery","")
    event=request.headers.get("X-Gitea-Event","")
    if not delivery or len(delivery)>100 or not event or len(event)>100: raise HTTPException(400,"Invalid delivery")
    try:
        payload=json.loads(body)
        external_id=str(payload["repository"]["id"])
    except (ValueError,KeyError,TypeError): raise HTTPException(422,"Invalid payload") from None
    with session_factory()() as db,db.begin():
        ids=list(db.scalars(select(Repository.id).where(Repository.provider=="gitea",Repository.instance==os.getenv("GITEA_BASE_URL","").rstrip("/"),Repository.external_id==external_id)))
        for rid in ids:
            stmt=insert(WebhookDelivery).values(repository_id=rid,delivery_id=delivery,event=event).on_conflict_do_nothing(index_elements=["repository_id","delivery_id"])
            db.execute(stmt)
        if event in ("issues","issue_comment"):
            # Only a hint: the issue worker re-reads the issue from Gitea instead of trusting the payload.
            mark_due(db,ids)
    return {"accepted":True}
