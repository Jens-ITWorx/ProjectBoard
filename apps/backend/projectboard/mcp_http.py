"""Deploy behind TLS reverse proxy; no shared service credential."""
import os
from urllib.parse import urlsplit
import httpx
from starlette.responses import JSONResponse
from .mcp_server import mcp,request_subject,request_token,upstream_tls

METADATA_PATH = "/.well-known/oauth-protected-resource/mcp"
# Some clients, ChatGPT among them, also probe the root form of RFC 9728 discovery.
METADATA_PATHS = {METADATA_PATH, "/.well-known/oauth-protected-resource"}
DEFAULT_SCOPES = "openid profile offline_access"


def https_url(value):
    if any(char.isspace() or char in '"\\' for char in value):
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment:
        return None
    return parsed


def resource_metadata():
    resource = os.getenv("MCP_RESOURCE_URL", "")
    issuer = os.getenv("MCP_AUTHORIZATION_SERVER", "")
    if not resource and not issuer:
        return None, None
    parsed = https_url(resource)
    if parsed is None or parsed.path != "/mcp" or https_url(issuer) is None:
        raise ValueError("Invalid MCP authorization discovery configuration")
    scopes = [scope for scope in os.getenv("MCP_SCOPES", DEFAULT_SCOPES).split() if scope]
    metadata = {"resource":resource,"authorization_servers":[issuer],"bearer_methods_supported":["header"],"resource_name":"ProjectBoard"}
    if scopes:
        metadata["scopes_supported"] = scopes
    return metadata, f"https://{parsed.netloc}{METADATA_PATH}"


class AuthenticatedMCP:
    def __init__(self,app): self.app=app
    async def __call__(self,scope,receive,send):
        if scope["type"]!="http":
            return await self.app(scope,receive,send)
        headers=dict(scope["headers"])
        origin=headers.get(b"origin",b"").decode("latin1")
        allowed={s.strip() for s in os.getenv("MCP_ALLOWED_ORIGINS","").split(",") if s.strip()}
        auth=headers.get(b"authorization",b"").decode("latin1")
        try:
            metadata, metadata_url = resource_metadata()
        except ValueError:
            await JSONResponse({"error":"Authorization unavailable"},status_code=503)(scope,receive,send)
            return
        async def reject(status):
            challenge = f'Bearer resource_metadata="{metadata_url}"' if metadata_url else "Bearer"
            await JSONResponse({"error":"Access denied"},status_code=status,headers={"WWW-Authenticate":challenge} if status==401 else {})(scope,receive,send)
        if origin and origin not in allowed: return await reject(403)
        if scope["path"] in METADATA_PATHS and metadata is not None and scope["method"] == "GET":
            cors = {"Access-Control-Allow-Origin":origin, "Vary":"Origin"} if origin else {}
            return await JSONResponse(metadata,headers=cors)(scope,receive,send)
        if not auth.startswith("Bearer ") or not auth[7:]: return await reject(401)
        base=os.getenv("PROJECTBOARD_API_URL", "").rstrip("/")
        if https_url(base) is None: return await reject(503)
        try:
            async with httpx.AsyncClient(timeout=10,follow_redirects=False,trust_env=False,verify=upstream_tls()) as client:
                result=await client.get(base+"/api/v1/me",headers={"Authorization":auth})
            if result.status_code in (401, 403): return await reject(401)
            if result.status_code!=200: return await reject(503)
        except (httpx.HTTPError, OSError): return await reject(503)
        try: subject=result.json().get("subject")
        except (ValueError, AttributeError): subject=None  # only decides which tools are listed
        token,caller=request_token.set(auth[7:]),request_subject.set(subject)
        try: await self.app(scope,receive,send)
        finally:
            request_token.reset(token)
            request_subject.reset(caller)

app=AuthenticatedMCP(mcp.streamable_http_app())
