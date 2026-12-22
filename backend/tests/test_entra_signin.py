"""Microsoft (Entra ID) sign-in: app/entra.py checks the ID token, POST /auth/microsoft finds or adds the person.

No real Microsoft, network or database: the tests make their own RSA key pair and sign ID tokens with it, the lookup of
Microsoft's published keys is replaced by that public key, an in-memory SQLite database stands in for Postgres, and any
network connection other than loopback fails the test.
"""
from __future__ import annotations

import contextlib
import socket
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import auth, entra
from app.db.models import AuditLog, Base, User
from app.routers import auth as auth_router

TENANT = "11111111-2222-3333-4444-555555555555"
CLIENT = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
ISSUER = f"https://login.microsoftonline.com/{TENANT}/v2.0"

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Any connection other than loopback (TestClient's own on Windows) fails the test."""
    real_connect = socket.socket.connect

    def guarded(self, address):
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"test tried to reach the network: {address!r}")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded)


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    """Microsoft sign-in set up for the test tenant; Microsoft's keys are the test key's public half."""
    monkeypatch.setenv("ENTRA_TENANT_ID", TENANT)
    monkeypatch.setenv("ENTRA_CLIENT_ID", CLIENT)
    monkeypatch.delenv("ENTRA_ALLOWED_DOMAINS", raising=False)
    monkeypatch.setattr(entra, "_signing_key", lambda id_token, settings: KEY.public_key())
    monkeypatch.setattr(auth, "_SECRET_KEY", "test-secret-key")


def make_token(key=KEY, algorithm="RS256", **overrides) -> str:
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": CLIENT,
        "tid": TENANT,
        "iat": now,
        "nbf": now,
        "exp": now + 3600,
        "name": "Priya Shah",
        "preferred_username": "Priya.Shah@dynatechconsultancy.com",
        "oid": "00000000-0000-0000-0000-000000000042",
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm=algorithm, headers={"kid": "test-key"})


def refused(token: str) -> entra.EntraError:
    with pytest.raises(entra.EntraError) as caught:
        entra.verify_id_token(token)
    return caught.value


# --- the token check -------------------------------------------------------------------------------------------------


def test_valid_token_gives_the_person():
    identity = entra.verify_id_token(make_token())
    assert identity.email == "priya.shah@dynatechconsultancy.com"  # lower-cased
    assert identity.name == "Priya Shah"
    assert identity.oid == "00000000-0000-0000-0000-000000000042"


def test_email_claim_is_preferred_over_the_user_name():
    identity = entra.verify_id_token(make_token(email="priya@dynatechconsultancy.com"))
    assert identity.email == "priya@dynatechconsultancy.com"


def test_name_falls_back_to_the_email():
    identity = entra.verify_id_token(make_token(name=None))
    assert identity.name == "priya.shah"


@pytest.mark.parametrize(
    "overrides",
    [
        {"aud": "99999999-0000-0000-0000-000000000000"},  # issued for another app
        {"iss": "https://login.microsoftonline.com/99999999-0000-0000-0000-000000000000/v2.0"},  # another tenant
        {"tid": "99999999-0000-0000-0000-000000000000"},  # right issuer, other tenant id
        {"exp": int(time.time()) - 3600},  # expired an hour ago
        {"tid": None},  # tenant id missing
    ],
)
def test_wrong_or_expired_tokens_are_refused(overrides):
    error = refused(make_token(**overrides))
    assert error.kind == entra.INVALID
    assert error.message == entra.SIGN_IN_FAILED


def test_token_signed_with_another_key_is_refused():
    assert refused(make_token(key=OTHER_KEY)).kind == entra.INVALID


def test_only_rs256_is_accepted():
    assert refused(make_token(key="a-shared-secret-long-enough-for-hs256-signing", algorithm="HS256")).kind == entra.INVALID


def test_garbage_is_refused():
    assert refused("not-a-token").kind == entra.INVALID


def test_another_domain_is_refused():
    error = refused(make_token(preferred_username="someone@gmail.com"))
    assert error.kind == entra.WRONG_DOMAIN
    assert error.message == "Use your Dynatech Microsoft account."


def test_allowed_domains_come_from_the_settings(monkeypatch):
    monkeypatch.setenv("ENTRA_ALLOWED_DOMAINS", "@Example.com, dynatechconsultancy.com")
    assert entra.verify_id_token(make_token(preferred_username="a@example.com")).email == "a@example.com"


def test_no_email_is_refused():
    error = refused(make_token(preferred_username=None))
    assert error.kind == entra.INVALID
    assert "email" in error.message


def test_not_set_up(monkeypatch):
    monkeypatch.delenv("ENTRA_CLIENT_ID")
    assert entra.entra_settings() is None
    assert refused(make_token()).kind == entra.NOT_CONFIGURED


# --- the endpoint ----------------------------------------------------------------------------------------------------


@pytest.fixture
def db(monkeypatch):
    """An in-memory database with one password user, an Admin, whose email Priya's Microsoft account shares."""
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, future=True)

    @contextlib.contextmanager
    def get_session():
        session = factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    monkeypatch.setattr(auth_router, "get_session", get_session)
    with get_session() as s:
        s.add(User(id=1, email="ada@dynatechconsultancy.com", name="Ada", role="admin", password_hash="bcrypt-hash"))
    return get_session


@pytest.fixture
def client(db):
    app = FastAPI()
    app.include_router(auth_router.router)
    return TestClient(app)


def signed_in_user_id(token: str) -> int:
    return auth._decode_token(token)


def test_first_sign_in_adds_the_person_as_a_user(client, db):
    response = client.post("/auth/microsoft", json={"id_token": make_token()})
    assert response.status_code == 200
    body = response.json()
    assert body["user"]["email"] == "priya.shah@dynatechconsultancy.com"
    assert body["user"]["name"] == "Priya Shah"
    assert body["user"]["role"] == "user"
    assert signed_in_user_id(body["token"]) == body["user"]["id"]
    with db() as s:
        user = s.query(User).filter_by(email="priya.shah@dynatechconsultancy.com").one()
        assert user.password_hash is None
        log = s.query(AuditLog).filter_by(action="microsoft_sign_in").one()
        assert log.user_id == user.id
        assert log.details == {"created": True, "method": "microsoft", "ip": "testclient"}


def test_second_sign_in_uses_the_same_person(client, db):
    first = client.post("/auth/microsoft", json={"id_token": make_token()}).json()
    second = client.post("/auth/microsoft", json={"id_token": make_token()}).json()
    assert first["user"]["id"] == second["user"]["id"]
    with db() as s:
        assert s.query(User).count() == 2  # Ada and Priya
        logs = s.query(AuditLog).filter_by(action="microsoft_sign_in").order_by(AuditLog.id).all()
        assert [log.details["created"] for log in logs] == [True, False]


def test_password_user_with_the_same_email_keeps_their_role(client, db):
    token = make_token(preferred_username="Ada@DynatechConsultancy.com", name="Ada Lovelace")
    body = client.post("/auth/microsoft", json={"id_token": token}).json()
    assert body["user"] == {"id": 1, "email": "ada@dynatechconsultancy.com", "name": "Ada", "role": "admin"}
    with db() as s:
        ada = s.get(User, 1)
        assert ada.password_hash == "bcrypt-hash"  # password sign-in still works for her
        assert s.query(User).count() == 1


def test_microsoft_only_person_cannot_use_the_password_form(client):
    client.post("/auth/microsoft", json={"id_token": make_token()})
    response = client.post("/auth/login", json={"email": "priya.shah@dynatechconsultancy.com", "password": ""})
    assert response.status_code == 401


def test_refusals_map_to_status_codes(client, monkeypatch, db):
    assert client.post("/auth/microsoft", json={"id_token": make_token(aud="someone-else")}).status_code == 401
    other = client.post("/auth/microsoft", json={"id_token": make_token(preferred_username="x@gmail.com")})
    assert other.status_code == 403
    assert other.json()["detail"] == "Use your Dynatech Microsoft account."
    monkeypatch.delenv("ENTRA_TENANT_ID")
    off = client.post("/auth/microsoft", json={"id_token": make_token()})
    assert off.status_code == 503
    assert off.json()["detail"] == "Microsoft sign-in is not set up yet."
    with db() as s:
        assert s.query(User).count() == 1  # nobody was added by a refused sign-in
