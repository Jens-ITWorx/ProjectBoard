import os
from urllib.parse import urlsplit
import httpx

class GiteaProvider:
    """Single administrator-configured instance; no user-controlled outbound URL."""
    def __init__(self):
        self.base=os.environ["GITEA_BASE_URL"].rstrip("/")
        parsed=urlsplit(self.base)
        if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("GITEA_BASE_URL must be an HTTPS instance URL")
        self.token=os.environ["GITEA_TOKEN"]
    def repositories(self,page:int=1,limit:int=50):
        with httpx.Client(timeout=10,follow_redirects=False,trust_env=False) as client:
            response=client.get(self.base+"/api/v1/user/repos",headers={"Authorization":"token "+self.token},params={"page":page,"limit":limit})
            response.raise_for_status()
            return [{"external_id":str(r["id"]),"name":r["name"],"full_name":r["full_name"],"private":r["private"],"default_branch":r["default_branch"]} for r in response.json()]
