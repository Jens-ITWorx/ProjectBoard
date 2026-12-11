import logging,time,uuid,os,hashlib
from starlette.responses import JSONResponse
from collections import OrderedDict
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from threading import Lock
from collections import Counter
log=logging.getLogger("projectboard.requests")
counts=Counter()
lock=Lock()
buckets=OrderedDict()
limit=max(1,int(os.getenv('PROJECTBOARD_RATE_LIMIT','300')))
class OperationsMiddleware(BaseHTTPMiddleware):
    async def dispatch(self,request:Request,call_next):
        rid=uuid.uuid4().hex
        start=time.monotonic()
        status=500
        try:
            if request.url.path.startswith("/api/"):
                auth=request.headers.get("authorization","")
                key=hashlib.sha256(auth.encode()).digest() if auth else "anonymous"
                ip=request.client.host if request.client else "unknown"
                now=int(time.monotonic()//60)
                with lock:
                    exceeded=False
                    for bucket,cap in ((("token",key),limit),(("ip",ip),limit*5)):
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
            status=response.status_code
            response.headers["X-Request-ID"]=rid
            response.headers["X-Content-Type-Options"]="nosniff"
            response.headers["Referrer-Policy"]="no-referrer"
            if request.url.path.startswith("/api/"):response.headers["Cache-Control"]="no-store"
            return response
        finally:
            with lock:counts[status//100]+=1
            log.info("request_id=%s method=%s status=%s duration_ms=%.1f",rid,request.method,status,(time.monotonic()-start)*1000)
def metrics():
    with lock:return "# TYPE projectboard_http_requests_total counter\n"+"".join(f'projectboard_http_requests_total{{status_class="{k}xx"}} {v}\n' for k,v in sorted(counts.items()))
