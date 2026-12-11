"""Loopback OIDC issuer for browser tests. Use only with a disposable database."""
import base64
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse

CLIENT_ID = "projectboard-test"
SUBJECT = "browser-fixture"
APP_URL = "http://127.0.0.1:4174"
ISSUER = "http://127.0.0.1:4190"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
CODES: dict[str, tuple[str, str]] = {}
app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=[APP_URL], allow_methods=["GET", "POST"])


@app.get("/.well-known/openid-configuration")
def discovery():
    return {
        "issuer": ISSUER,
        "authorization_endpoint": f"{ISSUER}/authorize",
        "token_endpoint": f"{ISSUER}/token",
        "jwks_uri": f"{ISSUER}/jwks",
        "response_types_supported": ["code"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["RS256"],
        "code_challenge_methods_supported": ["S256"],
    }


@app.get("/jwks")
def jwks():
    key = jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True)
    return {"keys": [{**key, "kid": "browser-fixture", "alg": "RS256"}]}


@app.get("/authorize")
def authorize(client_id: str, redirect_uri: str, state: str,
              code_challenge: str, code_challenge_method: str, response_type: str, nonce: str = ""):
    if (client_id, redirect_uri, code_challenge_method, response_type) != (CLIENT_ID, f"{APP_URL}/", "S256", "code"):
        raise HTTPException(400)
    code = secrets.token_urlsafe(24)
    CODES[code] = (code_challenge, nonce)
    return RedirectResponse(f"{redirect_uri}?{urlencode({'code': code, 'state': state})}")


@app.post("/token")
def token(code: str = Form(), code_verifier: str = Form(), client_id: str = Form(),
          redirect_uri: str = Form(), grant_type: str = Form()):
    if (client_id, redirect_uri, grant_type) != (CLIENT_ID, f"{APP_URL}/", "authorization_code"):
        raise HTTPException(400)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode()).digest()).decode().rstrip("=")
    stored = CODES.pop(code, None)
    if stored is None or stored[0] != challenge:
        raise HTTPException(400)
    now = datetime.now(timezone.utc)
    claims = {"iss": ISSUER, "aud": CLIENT_ID, "sub": SUBJECT, "iat": now, "exp": now + timedelta(minutes=5)}
    id_claims = {**claims, "name": "Browser fixture"}
    if stored[1]:
        id_claims["nonce"] = stored[1]
    def sign(payload):
        return jwt.encode(payload, KEY, algorithm="RS256", headers={"kid": "browser-fixture"})
    return {"access_token": sign(claims), "id_token": sign(id_claims), "token_type": "Bearer", "expires_in": 300}
