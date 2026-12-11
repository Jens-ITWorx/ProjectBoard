from sqlalchemy import select
from .verification_models import Criterion,Evidence,Review

def evaluate(db,task_id):
    results=[]
    for c in db.scalars(select(Criterion).where(Criterion.task_id==task_id,Criterion.active.is_(True)).order_by(Criterion.id)):
        items=[]
        for e in db.scalars(select(Evidence).where(Evidence.criterion_id==c.id).order_by(Evidence.created_at,Evidence.id)):
            reviews=list(db.scalars(select(Review).where(Review.evidence_id==e.id).order_by(Review.created_at.desc(),Review.id.desc())))
            items.append({"id":e.id,"kind":e.kind,"reference":e.reference,"attestation":e.attestation,"submitted_by":e.submitted_by,"decision":reviews[0].decision if reviews else "pending","reviews":[{"id":r.id,"decision":r.decision,"reviewer":r.reviewer,"note":r.note,"created_at":r.created_at} for r in reviews]})
        passed=any(e["decision"]=="approved" for e in items)
        results.append({"id":c.id,"description":c.description,"required":c.required,"passed":passed,"evidence":items})
    return {"passed":all(c["passed"] for c in results if c["required"]),"criteria":results}
