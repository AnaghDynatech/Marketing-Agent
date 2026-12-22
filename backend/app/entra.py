"""Microsoft (Entra ID) sign-in: checks the ID token the browser got from Microsoft and says who signed in.

The browser signs in with MSAL (authorization code with PKCE; there is no client secret anywhere) and sends
Microsoft's ID token once to POST /auth/microsoft. This module checks that token against the signing keys Microsoft
publishes for our tenant. The router then finds or creates the user and hands out the app's own sign-in token
(app.auth.create_token), so nothing after sign-in changes.

Settings, in backend/.env:
- ENTRA_TENANT_ID and ENTRA_CLIENT_ID: the Directory (tenant) ID and Application (client) ID from the app
  registration's Overview page. Neither is a secret. Without both, Microsoft sign-in is off.
- ENTRA_ALLOWED_DOMAINS: comma-separated email domains that may sign in (default dynatechconsultancy.com).
"""
from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass

import jwt
from dotenv import load_dotenv

from app.db.session import BACKEND_DIR

load_dotenv(BACKEND_DIR / ".env")

logger = logging.getLogger(__name__)

LOGIN_HOST = "https://login.microsoftonline.com"
DEFAULT_ALLOWED_DOMAINS = ("dynatechconsultancy.com",)
LEEWAY_SECONDS = 60  # allows for a small clock difference between Microsoft and this server
KEYS_CACHE_SECONDS = 3600  # Microsoft rotates its keys rarely; an unknown key id makes the client fetch them again

NOT_CONFIGURED = "not_configured"
INVALID = "invalid"
WRONG_DOMAIN = "domain"

SIGN_IN_FAILED = "Microsoft sign-in failed. Please try again."


class EntraError(Exception):
    """Microsoft sign-in refused. `kind` is NOT_CONFIGURED, INVALID or WRONG_DOMAIN; `message` is shown to the person;
    `email` is the address Microsoft gave, when it gave one (for the Activity log)."""

    def __init__(self, kind: str, message: str, email: str | None = None):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.email = email


@dataclass(frozen=True)
class EntraSettings:
    tenant_id: str
    client_id: str
    allowed_domains: tuple[str, ...]

    @property
    def issuer(self) -> str:
        return f"{LOGIN_HOST}/{self.tenant_id}/v2.0"

    @property
    def keys_url(self) -> str:
        return f"{LOGIN_HOST}/{self.tenant_id}/discovery/v2.0/keys"


@dataclass(frozen=True)
class MicrosoftIdentity:
    email: str
    name: str
    oid: str | None


def entra_settings() -> EntraSettings | None:
    """The tenant, client and allowed domains, or None when Microsoft sign-in is not set up."""
    tenant_id = os.getenv("ENTRA_TENANT_ID", "").strip().lower()
    client_id = os.getenv("ENTRA_CLIENT_ID", "").strip().lower()
    if not tenant_id or not client_id:
        return None
    domains = tuple(
        part.strip().lower().lstrip("@")
        for part in os.getenv("ENTRA_ALLOWED_DOMAINS", "").split(",")
        if part.strip()
    )
    return EntraSettings(tenant_id=tenant_id, client_id=client_id, allowed_domains=domains or DEFAULT_ALLOWED_DOMAINS)


_key_clients: dict[str, jwt.PyJWKClient] = {}
_key_clients_lock = threading.Lock()


def _signing_key(id_token: str, settings: EntraSettings):
    """The public key that should have signed this token, from Microsoft's published keys (cached per tenant)."""
    with _key_clients_lock:
        client = _key_clients.get(settings.keys_url)
        if client is None:
            client = jwt.PyJWKClient(settings.keys_url, cache_keys=True, lifespan=KEYS_CACHE_SECONDS, timeout=10)
            _key_clients[settings.keys_url] = client
    return client.get_signing_key_from_jwt(id_token).key


def verify_id_token(id_token: str, settings: EntraSettings | None = None) -> MicrosoftIdentity:
    """Who signed in, if `id_token` is a valid Microsoft ID token for our app and tenant from an allowed domain.

    Checks the signature (RS256 only), issuer, audience, tenant and expiry. Raises EntraError otherwise."""
    settings = settings or entra_settings()
    if settings is None:
        raise EntraError(NOT_CONFIGURED, "Microsoft sign-in is not set up yet.")

    try:
        key = _signing_key(id_token, settings)
        claims = jwt.decode(
            id_token,
            key,
            algorithms=["RS256"],
            audience=settings.client_id,
            issuer=settings.issuer,
            leeway=LEEWAY_SECONDS,
            options={"require": ["exp", "iat", "iss", "aud", "tid"]},
        )
    except (jwt.InvalidTokenError, jwt.PyJWKClientError) as exc:
        # The reason goes to the log only: the person sees one plain sentence.
        logger.warning("Microsoft sign-in refused: %s: %s", type(exc).__name__, exc)
        raise EntraError(INVALID, SIGN_IN_FAILED) from exc

    if str(claims.get("tid", "")).lower() != settings.tenant_id:
        logger.warning("Microsoft sign-in refused: token from another tenant")
        raise EntraError(INVALID, SIGN_IN_FAILED)

    email = str(claims.get("email") or claims.get("preferred_username") or "").strip().lower()
    if "@" not in email:
        logger.warning("Microsoft sign-in refused: no email address in the token")
        raise EntraError(INVALID, "Microsoft did not share your email address. Please try again.")
    if email.rsplit("@", 1)[1] not in settings.allowed_domains:
        raise EntraError(WRONG_DOMAIN, "Use your Dynatech Microsoft account.", email=email)

    name = str(claims.get("name") or "").strip() or email.split("@", 1)[0]
    oid = claims.get("oid")
    return MicrosoftIdentity(email=email, name=name[:200], oid=str(oid) if oid else None)
