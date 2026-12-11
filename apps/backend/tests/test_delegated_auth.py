from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from projectboard import auth
from projectboard.main import app

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ISSUER = "https://identity.example/application/o/projectboard/"


def token(aud, sub="user-1", iss=ISSUER):
    claims = {"iss": iss, "aud": aud, "sub": sub, "exp": datetime.now(timezone.utc) + timedelta(minutes=5)}
    return jwt.encode(claims, KEY, algorithm="RS256")


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("OIDC_ISSUER", ISSUER)
    monkeypatch.setenv("OIDC_AUDIENCE", "projectboard")
    monkeypatch.setenv("OIDC_JWKS_URL", "https://identity.example/jwks")
    monkeypatch.setenv("OIDC_DELEGATED_CLIENTS", '{"chatgpt-client":"chatgpt"}')
    monkeypatch.setattr(auth, "jwks_client", lambda url: SimpleNamespace(get_signing_key_from_jwt=lambda raw: SimpleNamespace(key=KEY.public_key())))
    client = TestClient(app)
    return lambda raw: client.get("/api/v1/me", headers={"Authorization": "Bearer " + raw})


def test_api_audience_keeps_the_user_subject(api):
    assert api(token("projectboard")).json() == {"subject": "user-1"}


def test_delegated_client_gets_a_separate_agent_subject(api):
    assert api(token("chatgpt-client")).json() == {"subject": "chatgpt:user-1"}


def test_unknown_audience_and_reserved_subjects_are_rejected(api, monkeypatch):
    assert api(token("other-client")).status_code == 401
    assert api(token("projectboard", sub="chatgpt:admin")).status_code == 401
    assert api(token("chatgpt-client", sub="x" * 250)).status_code == 401
    monkeypatch.setenv("OIDC_DELEGATED_CLIENTS", '{"chatgpt-client":"Bad Label"}')
    assert api(token("chatgpt-client")).status_code == 503
    monkeypatch.delenv("OIDC_DELEGATED_CLIENTS")
    assert api(token("chatgpt-client")).status_code == 401


def test_delegated_client_with_its_own_issuer(api, monkeypatch):
    other = "https://identity.example/application/o/projectboard-chatgpt/"
    monkeypatch.setenv("OIDC_DELEGATED_CLIENTS", '{"chatgpt-client":{"label":"chatgpt","issuer":"%s","jwks_url":"https://identity.example/chatgpt/jwks"}}' % other)
    assert api(token("chatgpt-client", iss=other)).json() == {"subject": "chatgpt:user-1"}
    # The delegated issuer cannot mint tokens for the API audience, nor the API issuer for this client.
    assert api(token("projectboard", iss=other)).status_code == 401
    assert api(token("chatgpt-client")).status_code == 401
    assert api(token("projectboard")).json() == {"subject": "user-1"}
    monkeypatch.setenv("OIDC_DELEGATED_CLIENTS", '{"chatgpt-client":{"label":"chatgpt","issuer":"http://insecure.example/"}}')
    assert api(token("projectboard")).status_code == 503
