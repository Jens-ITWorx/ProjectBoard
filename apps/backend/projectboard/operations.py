import hashlib,os,re,time
from collections import OrderedDict
from threading import Lock
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

# Process-local API rate limit (per credential and per client address) and the API's own response headers.
# Request IDs, the access log and metrics come from observability.Middleware, which wraps this one.
# The client address is the real one: nginx sets X-Forwarded-For and uvicorn trusts it only from the private network
# (FORWARDED_ALLOW_IPS). Nothing is shared between addresses, so one caller cannot use up another's budget.
lock=Lock()
buckets=OrderedDict()
limit=max(1,int(os.getenv('PROJECTBOARD_RATE_LIMIT','300')))
# Signed machine deliveries carry a signature instead of an Authorization header. They get their own budget, so
# other traffic from the same address cannot block them and they do not count as anonymous requests.
SIGNED=re.compile(r"/api/v1/(webhooks/[a-z]+|integrations/[0-9a-fA-F-]{32,36}/events)")


def budgets(request):
    """The (bucket, allowed per minute) pairs one request counts against."""
    ip=request.client.host if request.client else "unknown"
    if request.method=="POST" and SIGNED.fullmatch(request.url.path):
        return ((("signed",ip),limit*5),)
    auth=request.headers.get("authorization","")
    if not auth:
        return ((("anonymous",ip),limit),(("ip",ip),limit*5))
    # Random Authorization values each get a token bucket, but all of them count against the sender's address.
    return ((("token",hashlib.sha256(auth.encode("latin-1","replace")).digest()),limit),(("ip",ip),limit*5))


class OperationsMiddleware(BaseHTTPMiddleware):
    async def dispatch(self,request:Request,call_next):
        if request.url.path.startswith("/api/"):
            now=int(time.monotonic()//60)
            with lock:
                exceeded=False
                for bucket,cap in budgets(request):
                    minute,n=buckets.get(bucket,(now,0))
                    n=n+1 if minute==now else 1
                    buckets[bucket]=(now,n)
                    buckets.move_to_end(bucket)
                    exceeded=exceeded or n>cap
                while len(buckets)>10000:buckets.popitem(last=False)
            if exceeded:
                response=JSONResponse({"detail":"Rate limit exceeded"},status_code=429,headers={"Retry-After":"60"})
            else:response=await call_next(request)
        else:response=await call_next(request)
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["Referrer-Policy"]="no-referrer"
        if request.url.path.startswith("/api/"):response.headers["Cache-Control"]="no-store"
        return response
