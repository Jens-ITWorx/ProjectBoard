import json
import os
import re
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from functools import lru_cache

bearer = HTTPBearer(auto_error=False)
DELEGATE_LABEL = re.compile(r"^[a-z][a-z0-9-]{1,30}$")

@lru_cache(maxsize=4)
def jwks_client(url: str):
    return jwt.PyJWKClient(url, timeout=5)


def delegated_clients() -> dict[str, dict]:
    """OAuth client IDs whose tokens act as a separate, grant-limited agent identity.

    OIDC_DELEGATED_CLIENTS maps a client ID (the token audience) to a label, for example
    {"chatgpt-client-id": "chatgpt"}, or to {"label": "chatgpt", "issuer": "...", "jwks_url": "..."}
    when the client's tokens come from another issuer of the same identity provider. A token
    for such a client never carries the user's own rights: its subject becomes "<label>:<sub>",
    which needs its own agent grant.
    """
    raw = os.getenv("OIDC_DELEGATED_CLIENTS", "").strip()
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except ValueError:
        raise HTTPException(503, "Authentication not configured") from None
    if not isinstance(value, dict):
        raise HTTPException(503, "Authentication not configured")
    clients = {}
    for client, entry in value.items():
        entry = {"label": entry} if isinstance(entry, str) else entry
        if not (isinstance(client, str) and client and isinstance(entry, dict) and set(entry) <= {"label", "issuer", "jwks_url"}
                and isinstance(entry.get("label"), str) and DELEGATE_LABEL.match(entry["label"])
                and ("issuer" in entry) == ("jwks_url" in entry)
                and all(isinstance(entry[key], str) and entry[key].startswith("https://") for key in ("issuer", "jwks_url") if key in entry)):
            raise HTTPException(503, "Authentication not configured")
        clients[client] = entry
    return clients


def is_delegated(subject: str, delegates: dict[str, dict] | None = None) -> bool:
    labels = {entry["label"] for entry in (delegates if delegates is not None else delegated_clients()).values()}
    return subject.split(":", 1)[0] in labels if ":" in subject else False


def verify(raw: str, issuer: str, jwks: str, audiences: list[str]) -> dict:
    key = jwks_client(jwks).get_signing_key_from_jwt(raw)
    return jwt.decode(raw, key.key, algorithms=["RS256"], issuer=issuer, audience=audiences, options={"require": ["exp", "iss", "aud", "sub"]})


def identity(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if credentials is None:
        raise HTTPException(401, "Bearer token required", headers={"WWW-Authenticate": "Bearer"})
    issuer = os.getenv("OIDC_ISSUER")
    audience = os.getenv("OIDC_AUDIENCE")
    jwks = os.getenv("OIDC_JWKS_URL")
    if not all((issuer, audience, jwks)):
        raise HTTPException(503, "Authentication not configured")
    delegates = delegated_clients()
    raw = credentials.credentials
    try:
        # The unverified issuer only selects which configured issuer and key set verify the token.
        unverified = jwt.decode(raw, options={"verify_signature": False})
        own = [client for client, entry in delegates.items() if entry.get("issuer") and entry["issuer"] == unverified.get("iss")]
        if own:
            entry = delegates[own[0]]
            claims = verify(raw, entry["issuer"], entry["jwks_url"], [client for client in own if delegates[client]["jwks_url"] == entry["jwks_url"]])
        else:
            claims = verify(raw, issuer, jwks, [audience, *(client for client, entry in delegates.items() if not entry.get("issuer"))])
        if not isinstance(claims["sub"], str) or not claims["sub"]:
            raise jwt.InvalidTokenError("Invalid subject")
        audiences = claims["aud"] if isinstance(claims["aud"], list) else [claims["aud"]]
        if not own and audience in audiences:
            if is_delegated(claims["sub"], delegates):
                raise jwt.InvalidTokenError("Reserved subject")
            return claims["sub"]
        labels = {delegates[value]["label"] for value in audiences if value in delegates}
        if len(labels) != 1:
            raise jwt.InvalidTokenError("Ambiguous delegated audience")
        subject = f"{labels.pop()}:{claims['sub']}"
        if len(subject) > 255:
            raise jwt.InvalidTokenError("Invalid subject")
        return subject
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid token", headers={"WWW-Authenticate": "Bearer"}) from None
