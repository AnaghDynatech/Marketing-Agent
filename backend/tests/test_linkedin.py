"""LinkedIn posting, stage 1: the settings and the status the Admin card and the Approved page show (app/linkedin.py,
app/routers/linkedin.py). LinkedIn is a fake: no network, no real token."""
from __future__ import annotations

import json
import socket
import time
from datetime import datetime, timedelta, timezone

import pytest
import requests
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import linkedin
from app.auth import CurrentUser, get_current_user
from app.routers import linkedin as linkedin_router

from linkedin_fakes import CLIENT, SECRET, TOKEN, FakeLinkedIn, FakeResponse, introspection, no_network  # noqa: F401


@pytest.fixture
def fake(monkeypatch):
    fake = FakeLinkedIn()
    monkeypatch.setattr(linkedin, "_session", fake)
    for name in ("LINKEDIN_ORGANIZATION_ID", "LINKEDIN_API_VERSION"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LINKEDIN_ACCESS_TOKEN", TOKEN)
    monkeypatch.setenv("LINKEDIN_CLIENT_ID", CLIENT)
    monkeypatch.setenv("LINKEDIN_CLIENT_SECRET", SECRET)
    linkedin.clear_cache()
    yield fake
    linkedin.clear_cache()


def profile_ready(fake: FakeLinkedIn, days: float = 30):
    fake.on("POST", "/oauth/v2/introspectToken", introspection(days))
    fake.on("GET", "/v2/me", FakeResponse(200, {"id": "782bbtaQ", "localizedFirstName": "Caren",
                                                 "localizedLastName": "Francis", "vanityName": "caren-francis"}))


# ---------------------------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------------------------
def test_not_set_up_names_the_missing_settings_and_asks_linkedin_nothing(fake, monkeypatch):
    monkeypatch.delenv("LINKEDIN_ACCESS_TOKEN")
    monkeypatch.setenv("LINKEDIN_CLIENT_SECRET", "  ")
    result = linkedin.status()
    assert result["state"] == linkedin.NOT_SET_UP and result["can_post"] is False
    assert result["missing_settings"] == ["LINKEDIN_ACCESS_TOKEN", "LINKEDIN_CLIENT_SECRET"]
    assert "LINKEDIN_ACCESS_TOKEN, LINKEDIN_CLIENT_SECRET" in result["message"]
    assert fake.calls == []


def test_an_organization_urn_in_the_setting_is_read_as_its_number(fake, monkeypatch):
    monkeypatch.setenv("LINKEDIN_ORGANIZATION_ID", "urn:li:organization:2414183")
    settings = linkedin.linkedin_settings()
    assert settings.posts_to_page and settings.organization_id == "2414183"
    assert settings.page_url == "https://www.linkedin.com/company/2414183/"
    assert settings.api_version == linkedin.DEFAULT_API_VERSION


# ---------------------------------------------------------------------------------------------
# Personal profile (LINKEDIN_ORGANIZATION_ID empty)
# ---------------------------------------------------------------------------------------------
def test_profile_ready_says_whose_profile_and_when_the_token_expires(fake):
    profile_ready(fake, days=30.5)
    result = linkedin.status()
    assert result["state"] == linkedin.READY and result["can_post"] is True and result["message"] is None
    assert result["target"] == "profile" and result["author_name"] == "Caren Francis"
    assert result["days_left"] == 30 and result["expires_at"]
    assert result["page_url"] is None and result["organization_id"] is None
    # The introspection sends the app's ID and secret with the token, as a form; /v2/me sends only the token.
    method, url, kwargs = fake.calls[0]
    assert (method, url) == ("POST", "https://www.linkedin.com/oauth/v2/introspectToken")
    assert kwargs["data"] == {"client_id": CLIENT, "client_secret": SECRET, "token": TOKEN}
    method, url, kwargs = fake.calls[1]
    assert (method, url) == ("GET", "https://api.linkedin.com/v2/me")
    assert kwargs["headers"] == {"Authorization": f"Bearer {TOKEN}", "X-Restli-Protocol-Version": "2.0.0"}
    # The id /v2/me gives is the author of the posts.
    assert linkedin.cached_profile(linkedin.linkedin_settings()).urn == "urn:li:person:782bbtaQ"


def test_the_token_and_secret_never_appear_in_the_status(fake):
    profile_ready(fake)
    text = json.dumps(linkedin.status())
    assert TOKEN not in text and TOKEN[-12:] not in text and SECRET not in text


@pytest.mark.parametrize("days, state", [(6.9, linkedin.EXPIRES_SOON), (7.1, linkedin.READY)])
def test_fewer_than_seven_days_left_is_expires_soon_but_can_still_post(fake, days, state):
    profile_ready(fake, days=days)
    result = linkedin.status()
    assert result["state"] == state and result["can_post"] is True
    if state == linkedin.EXPIRES_SOON:
        assert "expires on" in result["message"] and "backend/.env" in result["message"]


@pytest.mark.parametrize("status, state, word", [("expired", linkedin.TOKEN_EXPIRED, "expired"),
                                                 ("revoked", linkedin.TOKEN_REVOKED, "revoked")])
def test_an_inactive_token_cannot_post_and_says_why(fake, status, state, word):
    fake.on("POST", "/oauth/v2/introspectToken", introspection(-1, active=False, status=status))
    result = linkedin.status()
    assert result["state"] == state and result["can_post"] is False and word in result["message"]
    assert fake.paths() == ["/oauth/v2/introspectToken"]  # nothing else is asked with a dead token


def test_a_token_without_the_posting_scope_names_what_is_missing(fake):
    fake.on("POST", "/oauth/v2/introspectToken", introspection(scope="r_basicprofile"))
    result = linkedin.status()
    assert result["state"] == linkedin.MISSING_SCOPES and result["can_post"] is False
    assert result["missing_scopes"] == ["w_member_social"]
    assert "w_member_social, r_basicprofile" in result["message"]


def test_without_basic_profile_linkedin_cannot_say_whose_profile(fake):
    fake.on("POST", "/oauth/v2/introspectToken", introspection())
    fake.on("GET", "/v2/me", FakeResponse(403, {"message": "Not enough permissions", "status": 403}))
    result = linkedin.status()
    assert result["state"] == linkedin.NO_PROFILE and "r_basicprofile" in result["message"]


@pytest.mark.parametrize("http, state", [(401, linkedin.BAD_CLIENT), (400, linkedin.TOKEN_INVALID)])
def test_linkedin_refusing_the_app_id_secret_or_token_is_said_plainly(fake, http, state):
    fake.on("POST", "/oauth/v2/introspectToken", FakeResponse(http, {"error": "invalid_request"}))
    result = linkedin.status()
    assert result["state"] == state and result["can_post"] is False and "backend/.env" in result["message"]


def test_linkedin_out_of_reach_is_unreachable_and_asked_again_after_a_minute(fake, monkeypatch):
    fake.on("POST", "/oauth/v2/introspectToken", requests.ConnectionError("down"))
    assert linkedin.status()["state"] == linkedin.UNREACHABLE
    profile_ready(fake)
    assert linkedin.status()["state"] == linkedin.UNREACHABLE  # still the minute's cached answer
    later = time.monotonic() + linkedin.FAILED_CHECK_CACHE_SECONDS + 1
    monkeypatch.setattr(linkedin.time, "monotonic", lambda: later)
    assert linkedin.status()["state"] == linkedin.READY


def test_the_answer_is_kept_ten_minutes_unless_asked_to_check_again(fake):
    profile_ready(fake)
    linkedin.status()
    linkedin.status()
    assert fake.paths().count("/oauth/v2/introspectToken") == 1
    assert fake.paths().count("/v2/me") == 1
    linkedin.status(refresh=True)
    assert fake.paths().count("/oauth/v2/introspectToken") == 2
    assert fake.paths().count("/v2/me") == 2  # Check again also asks whose token it is again


# ---------------------------------------------------------------------------------------------
# Company page (LINKEDIN_ORGANIZATION_ID set)
# ---------------------------------------------------------------------------------------------
@pytest.fixture
def page(fake, monkeypatch):
    monkeypatch.setenv("LINKEDIN_ORGANIZATION_ID", "2414183")
    monkeypatch.setenv("LINKEDIN_API_VERSION", "202611")
    fake.on("POST", "/oauth/v2/introspectToken", introspection(scope="w_organization_social,r_organization_social"))
    return fake


def test_page_ready_checks_access_with_the_rest_headers(page):
    page.on("GET", "/rest/posts", FakeResponse(200, {"elements": []}))
    result = linkedin.status()
    assert result["state"] == linkedin.READY and result["target"] == "page"
    assert result["page_url"] == "https://www.linkedin.com/company/2414183/" and result["author_name"] is None
    method, url, kwargs = page.calls[1]
    assert url == ("https://api.linkedin.com/rest/posts?q=author&author=urn%3Ali%3Aorganization%3A2414183&count=1")
    assert kwargs["headers"] == {"Authorization": f"Bearer {TOKEN}", "Linkedin-Version": "202611",
                                 "X-Restli-Protocol-Version": "2.0.0"}
    assert "/v2/me" not in page.paths()


def test_a_token_from_someone_who_is_not_a_page_admin_says_so(page):
    page.on("GET", "/rest/posts", FakeResponse(403, {"message": "Not enough permissions to access: posts"}))
    result = linkedin.status()
    assert result["state"] == linkedin.NO_PAGE_ACCESS and result["can_post"] is False
    assert result["message"] == "The LinkedIn account that made the token isn't an admin of that company page."


def test_a_page_token_needs_the_organization_scopes(fake, monkeypatch):
    monkeypatch.setenv("LINKEDIN_ORGANIZATION_ID", "2414183")
    fake.on("POST", "/oauth/v2/introspectToken", introspection(scope="w_member_social,r_basicprofile"))
    result = linkedin.status()
    assert result["state"] == linkedin.MISSING_SCOPES
    assert result["missing_scopes"] == ["w_organization_social", "r_organization_social"]


# ---------------------------------------------------------------------------------------------
# The endpoint
# ---------------------------------------------------------------------------------------------
def client_as(role: str) -> TestClient:
    app = FastAPI()
    app.include_router(linkedin_router.router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=1, email="u@example.com", name="U", role=role)
    return TestClient(app)


def test_anyone_signed_in_can_read_the_status_and_refresh_asks_again(fake):
    profile_ready(fake)
    client = client_as("user")
    first = client.get("/linkedin/status")
    assert first.status_code == 200 and first.json()["state"] == linkedin.READY
    assert TOKEN not in first.text and SECRET not in first.text
    client.get("/linkedin/status")
    assert fake.paths().count("/oauth/v2/introspectToken") == 1
    client.get("/linkedin/status?refresh=true")
    assert fake.paths().count("/oauth/v2/introspectToken") == 2


def test_the_status_needs_a_signed_in_person():
    app = FastAPI()
    app.include_router(linkedin_router.router)
    assert TestClient(app).get("/linkedin/status").status_code == 401
