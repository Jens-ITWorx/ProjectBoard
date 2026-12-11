import os
import httpx

class GitHubProvider:
    base="https://api.github.com"
    def __init__(self):
        self.token=os.environ["GITHUB_TOKEN"]
        if not self.token: raise ValueError("GitHub token missing")
    def repositories(self,page=1,limit=50):
        with httpx.Client(timeout=10,follow_redirects=False,trust_env=False) as client:
            response=client.get(self.base+"/user/repos",headers={"Authorization":"Bearer "+self.token,"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28"},params={"page":page,"per_page":limit})
            response.raise_for_status()
            return [{"external_id":str(r["id"]),"name":r["name"],"full_name":r["full_name"],"private":r["private"],"default_branch":r["default_branch"]} for r in response.json()]
