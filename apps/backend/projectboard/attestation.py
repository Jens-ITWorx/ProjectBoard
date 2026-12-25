import json
import os
import re
import httpx
from urllib.parse import quote

# PB-2102: newest statuses come first, so a required check that is not in these is not current.
MAX_STATUS_PAGES=10


def ci_requirements(provider, repository):
    configured = os.getenv("VERIFICATION_CI_REPOSITORY_CONTEXTS")
    if not configured:
        return tuple(sorted({value.strip() for value in
                             os.getenv("VERIFICATION_REQUIRED_CI_CONTEXTS", "").split(",")
                             if value.strip()}))
    policies = json.loads(configured)
    if not isinstance(policies, dict):
        raise ValueError("Invalid repository CI policy")
    required = policies.get(f"{provider}:{repository}".casefold(), [])
    if not isinstance(required, list) or not all(isinstance(value, str) and value.strip() for value in required):
        raise ValueError("Invalid repository CI contexts")
    return tuple(sorted(set(required)))


def attest(provider,repo,sha,kind,required_contexts=()):
    if not re.fullmatch(r"[a-fA-F0-9]{40}",sha): raise ValueError("Full commit SHA required")
    parts=repo.split("/")
    if len(parts)!=2 or any(not re.fullmatch(r"[A-Za-z0-9_.-]+",p) or p in {".",".."} for p in parts): raise ValueError("Invalid repository")
    github=provider.base=="https://api.github.com"
    base=provider.base+("/repos/" if github else "/api/v1/repos/")+"/".join(quote(p,safe="") for p in parts)
    headers={"Authorization":("Bearer " if github else "token ")+provider.token}
    with httpx.Client(timeout=15,follow_redirects=False,trust_env=False) as client:
        response=client.get(base+("/commits/" if github else "/git/commits/")+sha,headers=headers)
        response.raise_for_status()
        if response.json().get("sha","").lower()!=sha.lower(): return False
        if kind=="commit": return {"sha":sha.lower(),"kind":"commit"}
        if kind!="ci": raise ValueError("Unsupported attestation")
        if not required_contexts: return False
        response=client.get(base+"/commits/"+sha+"/status",headers=headers)
        response.raise_for_status()
        combined=response.json()
        if combined.get("state")!="success": return False
        contexts={}
        for page in range(1,MAX_STATUS_PAGES+1):
            response=client.get(base+"/commits/"+sha+"/statuses",headers=headers,params={"page":page,"per_page" if github else "limit":50})
            response.raise_for_status()
            rows=response.json()
            if not isinstance(rows,list): raise ValueError("Invalid statuses")
            for row in rows:
                if not isinstance(row,dict): raise ValueError("Invalid status")
                context=row.get("context")
                state=row.get("state" if github else "status")
                if not isinstance(context,str) or not context or not isinstance(state,str):
                    raise ValueError("Invalid status")
                contexts.setdefault(context,state)
            if len(rows)<50 or contexts.keys()>=set(required_contexts): break
        else: raise ValueError("Status pagination limit reached")
        if any(contexts.get(c)!="success" for c in required_contexts): return False
        return {"sha":sha.lower(),"kind":"ci","required_contexts":list(required_contexts),"contexts":contexts}
