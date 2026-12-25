import json
import os
import re
import jwt
from fastapi import Request, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from functools import lru_cache
from . import request_context

bearer = HTTPBearer(auto_error=False)
DELEGATE_LABEL = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
# Small clock differences between the identity provider and this host must not reject a fresh token.
CLOCK_LEEWAY = 30
# Token types that are never an API credential, as providers mark them in the `typ` claim or header.
OTHER_TOKEN_TYPES = {"id", "refresh", "offline", "logout", "logout+jwt", "dpop+jwt", "secevent+jwt"}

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


def person(subject: str) -> str:
    """The person behind a subject. A delegated client such as ChatGPT acts for the user whose subject it carries, so
    "chatgpt:alice" and "alice" are the same person when independence matters. Hermes workers and the executor are
    separate service identities, not somebody's assistant, and keep their own label."""
    if hermes(subject) or execution_worker(subject) or not is_delegated(subject):
        return subject
    return subject.split(":", 1)[1]


def authorized_parties() -> set[str]:
    """Optional OIDC_AUTHORIZED_PARTIES: the client IDs whose tokens people may use here (the `azp` claim)."""
    return {value.strip() for value in os.getenv("OIDC_AUTHORIZED_PARTIES", "").split(",") if value.strip()}


def verify(raw: str, issuer: str, jwks: str, audiences: list[str]) -> dict:
    key = jwks_client(jwks).get_signing_key_from_jwt(raw)
    claims = jwt.decode(raw, key.key, algorithms=["RS256"], issuer=issuer, audience=audiences, leeway=CLOCK_LEEWAY,
                        options={"require": ["exp", "iss", "aud", "sub"]})
    kinds = (claims.get("typ"), claims.get("token_use"), jwt.get_unverified_header(raw).get("typ"))
    if any(isinstance(kind, str) and kind.lower() in OTHER_TOKEN_TYPES for kind in kinds):
        raise jwt.InvalidTokenError("Not an access token")
    return claims


def hermes(subject: str) -> bool:
    return subject.startswith("hermes:")


def execution_worker(subject: str) -> bool:
    return subject.startswith("executor:")


def identity(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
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
        party = claims.get("azp")
        # A token that names a delegated client, as audience or as the party it was issued to, never carries the
        # person's own rights, also when it lists this application as an audience.
        labels = {delegates[value]["label"] for value in (*audiences, party) if isinstance(value, str) and value in delegates}
        if not own and not labels and audience in audiences:
            if is_delegated(claims["sub"], delegates):
                raise jwt.InvalidTokenError("Reserved subject")
            allowed = authorized_parties()
            if allowed and party not in allowed:
                raise jwt.InvalidTokenError("Unknown authorized party")
            subject = claims["sub"]
        else:
            if len(labels) != 1:
                raise jwt.InvalidTokenError("Ambiguous delegated audience")
            subject = f"{labels.pop()}:{claims['sub']}"
            if len(subject) > 255:
                raise jwt.InvalidTokenError("Invalid subject")
        if hermes(subject):
            from .agent_routes import agent_queue, ready_tasks, work_pack, lease
            from .workspaces import me, workspaces
            from .core import projects
            from .comments import add_comment, list_comments
            from .detail_routes import check_item
            from .verification_routes import status, submit
            from .code_routes import read_code
            from .execution_routes import request_execution, execution_status, finish_execution
            # PB-2003: besides the queue and its lease, a worker may comment, tick checklist items and submit
            # evidence on the card it holds a lease for (each write checks that lease), and read review state.
            if not is_delegated(subject, delegates) or request.scope.get("endpoint") not in {
                me, workspaces, projects, agent_queue, ready_tasks, work_pack, lease, add_comment, list_comments, check_item, status, submit,
                read_code, request_execution, execution_status, finish_execution
            }:
                raise HTTPException(403, "Restricted worker identity")
        if execution_worker(subject):
            from .workspaces import me, workspaces
            from .execution_routes import (execution_queue, execution_catalog, execution_summary, claim_execution, heartbeat_execution,
                                           fail_execution, complete_execution)
            if not is_delegated(subject, delegates) or request.scope.get("endpoint") not in {
                me, workspaces, execution_queue, execution_catalog, execution_summary, claim_execution, heartbeat_execution, fail_execution, complete_execution
            }:
                raise HTTPException(403, "Restricted independent executor identity")
        # PB-1401: remember a readable name for this subject (members list, activity), without trusting it for access.
        name = next((claims[k] for k in ("preferred_username", "name", "email") if isinstance(claims.get(k), str) and claims[k].strip()), None)
        request_context.remember(subject, name.strip()[:255] if name else None)
        return subject
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid token", headers={"WWW-Authenticate": "Bearer"}) from None
