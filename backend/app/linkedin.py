"""LinkedIn: the settings, whether the app can post right now (the token's state and who it posts as), and the calls
that publish a post (upload the image or the video, create the post) or delete it again. app/linkedin_posting.py
(posts) and app/linkedin_video_posting.py (saved videos) decide when to call them.

The app publishes approved posts itself through LinkedIn's Community Management API (the user's request, 22 Dec 2026).
Everything it needs lives in backend/.env; nothing is typed into the app. Restart the backend after changing them.

- LINKEDIN_ACCESS_TOKEN: a member token made in the LinkedIn developer portal's token generator. It lasts 60 days,
  then a new one goes in .env (the Admin page warns from 7 days before).
- LINKEDIN_CLIENT_ID, LINKEDIN_CLIENT_SECRET: the developer app's ID and secret (its Auth tab), used only to ask
  LinkedIn whether the token is still active and when it expires (token introspection).
- LINKEDIN_ORGANIZATION_ID: empty = posts go to the personal profile of whoever made the token (author
  urn:li:person:<id>; the token needs the scopes w_member_social and r_basicprofile, and the id is the one GET /v2/me
  gives). openid/profile are not an option: LinkedIn lets the Community Management API be the only product on its
  app, so "Sign In with LinkedIn using OpenID Connect" can't be added. A number = posts go to that company page
  (author urn:li:organization:<id>; scopes w_organization_social and r_organization_social, made by an admin of the
  page).
- LINKEDIN_API_VERSION: the Linkedin-Version header (YYYYMM), default DEFAULT_API_VERSION.

The token and the secret are never logged and never sent to the browser: `status()` says which settings are missing by
name only.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import quote, unquote

import requests
from dotenv import load_dotenv

from app.db.session import BACKEND_DIR

load_dotenv(BACKEND_DIR / ".env")

logger = logging.getLogger(__name__)

API = "https://api.linkedin.com"
OAUTH = "https://www.linkedin.com/oauth/v2"
DEFAULT_API_VERSION = "202611"
TIMEOUT_SECONDS = 20
STATUS_CACHE_SECONDS = 600  # the token's state is asked again at most every 10 minutes (Check again skips this)
FAILED_CHECK_CACHE_SECONDS = 60  # a check that could not reach LinkedIn is tried again sooner
EXPIRES_SOON_DAYS = 7

PERSON_SCOPES = ("w_member_social", "r_basicprofile")
ORGANIZATION_SCOPES = ("w_organization_social", "r_organization_social")

# The states status() reports; READY and EXPIRES_SOON can post.
NOT_SET_UP = "not_set_up"
READY = "ready"
EXPIRES_SOON = "expires_soon"
TOKEN_EXPIRED = "token_expired"
TOKEN_REVOKED = "token_revoked"
TOKEN_INVALID = "token_invalid"
BAD_CLIENT = "bad_client"
MISSING_SCOPES = "missing_scopes"
NO_PROFILE = "no_profile"
NO_PAGE_ACCESS = "no_page_access"
UNREACHABLE = "unreachable"
CAN_POST = (READY, EXPIRES_SOON)

# One HTTP session for every LinkedIn call (tests put a fake in its place).
_session = requests.Session()


class LinkedInError(Exception):
    """A LinkedIn call failed. `status` is the HTTP status (None when LinkedIn could not be reached); `message` is a
    plain sentence for the person; `code` is LinkedIn's own error code when it gave one."""

    def __init__(self, message: str, status: int | None = None, code: str | None = None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


@dataclass(frozen=True)
class LinkedInSettings:
    access_token: str
    client_id: str
    client_secret: str
    organization_id: str
    api_version: str

    @property
    def posts_to_page(self) -> bool:
        return bool(self.organization_id)

    @property
    def organization_urn(self) -> str:
        return f"urn:li:organization:{self.organization_id}"

    @property
    def page_url(self) -> str:
        return f"https://www.linkedin.com/company/{self.organization_id}/"

    @property
    def needed_scopes(self) -> tuple[str, ...]:
        return ORGANIZATION_SCOPES if self.posts_to_page else PERSON_SCOPES


_REQUIRED = ("LINKEDIN_ACCESS_TOKEN", "LINKEDIN_CLIENT_ID", "LINKEDIN_CLIENT_SECRET")


def missing_settings() -> list[str]:
    """The names of the required settings that are empty in backend/.env."""
    return [name for name in _REQUIRED if not os.getenv(name, "").strip()]


def linkedin_settings() -> LinkedInSettings | None:
    """The settings, or None while any required one is missing."""
    if missing_settings():
        return None
    organization_id = os.getenv("LINKEDIN_ORGANIZATION_ID", "").strip()
    if organization_id.startswith("urn:li:organization:"):
        organization_id = organization_id.rsplit(":", 1)[1]
    return LinkedInSettings(
        access_token=os.getenv("LINKEDIN_ACCESS_TOKEN", "").strip(),
        client_id=os.getenv("LINKEDIN_CLIENT_ID", "").strip(),
        client_secret=os.getenv("LINKEDIN_CLIENT_SECRET", "").strip(),
        organization_id=organization_id,
        api_version=os.getenv("LINKEDIN_API_VERSION", "").strip() or DEFAULT_API_VERSION,
    )


def rest_headers(settings: LinkedInSettings) -> dict[str, str]:
    """Headers for every /rest/ call."""
    return {
        "Authorization": f"Bearer {settings.access_token}",
        "Linkedin-Version": settings.api_version,
        "X-Restli-Protocol-Version": "2.0.0",
    }


def _error_text(resp: requests.Response) -> tuple[str, str | None]:
    """LinkedIn's own message and code from an error answer (they come as JSON), or the HTTP reason."""
    try:
        body = resp.json()
    except ValueError:
        return (resp.reason or f"HTTP {resp.status_code}"), None
    if not isinstance(body, dict):
        return (resp.reason or f"HTTP {resp.status_code}"), None
    message = str(body.get("message") or body.get("error_description") or body.get("error") or resp.reason or "")
    code = body.get("code") or body.get("serviceErrorCode") or body.get("error")
    return message or f"HTTP {resp.status_code}", (str(code) if code is not None else None)


def call(method: str, url: str, **kwargs) -> requests.Response:
    """One LinkedIn call. Raises LinkedInError when LinkedIn cannot be reached; the caller reads the status."""
    try:
        return _session.request(method, url, timeout=kwargs.pop("timeout", TIMEOUT_SECONDS), **kwargs)
    except requests.RequestException as exc:
        logger.warning("LinkedIn %s %s could not be reached: %s", method, url.split("?")[0], type(exc).__name__)
        raise LinkedInError("LinkedIn could not be reached. Please try again.") from exc


# A request that is safe to repeat (reading, starting an upload, sending a part, deleting) is tried again when the
# connection drops or LinkedIn has a passing server problem: posting a video takes many calls, and one network blip
# shouldn't end it. Creating a post is never repeated this way (it could post twice).
RETRY_WAITS_SECONDS = (2, 5)  # the waits before the second and the third try


def call_again(method: str, url: str, **kwargs) -> requests.Response:
    """call() for a request that is safe to repeat: tried up to 3 times while LinkedIn can't be reached or answers
    with a server error (5xx). Returns the last answer, or raises the last LinkedInError."""
    for wait in (*RETRY_WAITS_SECONDS, None):
        try:
            resp = call(method, url, **kwargs)
        except LinkedInError:
            if wait is None:
                raise
        else:
            if resp.status_code < 500 or wait is None:
                return resp
        _sleep(wait)
    raise AssertionError("unreachable")


# ---------------------------------------------------------------------------------------------
# The token's state and who it posts as
# ---------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class TokenInfo:
    active: bool
    status: str  # active | expired | revoked (LinkedIn's word; "expired" when it gave none for an inactive token)
    expires_at: datetime | None
    scopes: tuple[str, ...]


def introspect(settings: LinkedInSettings) -> TokenInfo:
    """Asks LinkedIn about the token (POST /oauth/v2/introspectToken). Raises LinkedInError with `code` BAD_CLIENT or
    TOKEN_INVALID when LinkedIn refuses the app's ID and secret or does not know the token."""
    resp = call(
        "POST",
        f"{OAUTH}/introspectToken",
        data={"client_id": settings.client_id, "client_secret": settings.client_secret, "token": settings.access_token},
    )
    if resp.status_code == 401:
        raise LinkedInError("LinkedIn refused the client ID or secret in backend/.env.", 401, BAD_CLIENT)
    if resp.status_code == 400:
        raise LinkedInError("LinkedIn does not recognise the client ID or the token in backend/.env.", 400,
                            TOKEN_INVALID)
    if resp.status_code != 200:
        message, _ = _error_text(resp)
        raise LinkedInError(f"LinkedIn could not check the token: {message}", resp.status_code)
    body = resp.json()
    expires = body.get("expires_at")
    scopes = tuple(s.strip() for s in str(body.get("scope") or "").replace(" ", ",").split(",") if s.strip())
    active = bool(body.get("active"))
    return TokenInfo(
        active=active,
        status=str(body.get("status") or ("active" if active else "expired")).lower(),
        expires_at=datetime.fromtimestamp(int(expires), tz=timezone.utc) if expires else None,
        scopes=scopes,
    )


@dataclass(frozen=True)
class Profile:
    person_id: str
    name: str
    vanity_name: str = ""

    @property
    def urn(self) -> str:
        return f"urn:li:person:{self.person_id}"

    @property
    def url(self) -> str | None:
        return f"https://www.linkedin.com/in/{quote(self.vanity_name)}/" if self.vanity_name else None


def own_profile(settings: LinkedInSettings) -> Profile:
    """Whose token it is (GET /v2/me; needs the r_basicprofile scope). The id it gives is the one posts are
    authored with (urn:li:person:<id>)."""
    resp = call_again(
        "GET",
        f"{API}/v2/me",
        headers={"Authorization": f"Bearer {settings.access_token}", "X-Restli-Protocol-Version": "2.0.0"},
    )
    if resp.status_code != 200:
        message, code = _error_text(resp)
        raise LinkedInError(f"LinkedIn would not say whose token this is: {message}", resp.status_code, code)
    body = resp.json()
    person_id = str(body.get("id") or "").strip()
    if not person_id:
        raise LinkedInError("LinkedIn gave no member ID for this token.", 200)
    name = " ".join(str(body.get(k) or "").strip() for k in ("localizedFirstName", "localizedLastName")).strip()
    return Profile(person_id=person_id, name=name, vanity_name=str(body.get("vanityName") or "").strip())


def check_page_access(settings: LinkedInSettings) -> None:
    """Raises LinkedInError unless the token may read the company page's posts, which LinkedIn allows only to the
    page's admins and content posters (GET /rest/posts?q=author, one post)."""
    author = quote(settings.organization_urn, safe="")
    resp = call("GET", f"{API}/rest/posts?q=author&author={author}&count=1", headers=rest_headers(settings))
    if resp.status_code == 200:
        return
    message, code = _error_text(resp)
    if resp.status_code == 403:
        raise LinkedInError("The LinkedIn account that made the token isn't an admin of that company page.", 403, code)
    raise LinkedInError(f"LinkedIn did not open the company page: {message}", resp.status_code, code)


# ---------------------------------------------------------------------------------------------
# status(): what the Admin card and the Approved page show
# ---------------------------------------------------------------------------------------------
_cache: dict[str, tuple[float, dict]] = {}
_cache_lock = threading.Lock()
_profile_cache: dict[str, Profile] = {}  # token's last characters -> whose token it is (posting needs the person URN)


def _token_key(settings: LinkedInSettings) -> str:
    """Tells tokens apart in the caches without keeping the token itself as a key."""
    return f"{len(settings.access_token)}:{settings.access_token[-12:]}:{settings.organization_id}"


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()
        _profile_cache.clear()


def cached_profile(settings: LinkedInSettings) -> Profile:
    """The token's profile, asked once per token."""
    key = _token_key(settings)
    with _cache_lock:
        known = _profile_cache.get(key)
    if known is not None:
        return known
    profile = own_profile(settings)
    with _cache_lock:
        _profile_cache[key] = profile
    return profile


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _base(settings: LinkedInSettings | None) -> dict:
    return {
        "configured": settings is not None,
        "missing_settings": missing_settings(),
        "target": None if settings is None else ("page" if settings.posts_to_page else "profile"),
        "organization_id": settings.organization_id if settings and settings.posts_to_page else None,
        "page_url": settings.page_url if settings and settings.posts_to_page else None,
        "author_name": None,
        "profile_url": None,
        "expires_at": None,
        "days_left": None,
        "missing_scopes": [],
        "checked_at": _now().isoformat(),
    }


def _result(base: dict, state: str, message: str | None = None, **extra) -> dict:
    return {**base, **extra, "state": state, "can_post": state in CAN_POST, "message": message}


def _check(settings: LinkedInSettings | None) -> dict:
    base = _base(settings)
    if settings is None:
        names = ", ".join(base["missing_settings"])
        return _result(base, NOT_SET_UP, f"Add {names} to backend/.env, then restart the backend.")

    try:
        token = introspect(settings)
    except LinkedInError as exc:
        state = exc.code if exc.code in (BAD_CLIENT, TOKEN_INVALID) else UNREACHABLE
        return _result(base, state, exc.message)

    expires_at = token.expires_at
    days_left = None
    if expires_at is not None:
        days_left = max(0, int((expires_at - _now()).total_seconds() // 86400))
    base = {**base, "expires_at": expires_at.isoformat() if expires_at else None, "days_left": days_left}
    if not token.active:
        if token.status == "revoked":
            return _result(base, TOKEN_REVOKED, "The LinkedIn token was revoked. Make a new one and put it in "
                                                "backend/.env, then restart the backend.")
        return _result(base, TOKEN_EXPIRED, "The LinkedIn token has expired. Make a new one and put it in "
                                            "backend/.env, then restart the backend.")

    missing = [s for s in settings.needed_scopes if token.scopes and s not in token.scopes]
    if missing:
        return _result(base, MISSING_SCOPES, f"The LinkedIn token lacks {', '.join(missing)}. Make a new one with "
                                             f"{', '.join(settings.needed_scopes)} ticked.", missing_scopes=missing)

    try:
        if settings.posts_to_page:
            check_page_access(settings)
        else:
            profile = cached_profile(settings)
            base = {**base, "author_name": profile.name or None, "profile_url": profile.url}
    except LinkedInError as exc:
        if exc.status is None:
            return _result(base, UNREACHABLE, exc.message)
        if settings.posts_to_page:
            return _result(base, NO_PAGE_ACCESS, exc.message)
        return _result(base, NO_PROFILE, "LinkedIn would not say whose token this is. Make the token with "
                                         "r_basicprofile ticked.")

    if days_left is not None and days_left < EXPIRES_SOON_DAYS:
        when = expires_at.strftime("%d %b %Y") if expires_at else ""
        return _result(base, EXPIRES_SOON, f"The LinkedIn token expires on {when}. Put a new one in backend/.env "
                                           f"before then and restart the backend.")
    return _result(base, READY)


def status(refresh: bool = False) -> dict:
    """Whether the app can post to LinkedIn now, and why not. Asked of LinkedIn at most every STATUS_CACHE_SECONDS
    (FAILED_CHECK_CACHE_SECONDS after a check that could not reach it); `refresh` asks again now."""
    settings = linkedin_settings()
    key = _token_key(settings) if settings else "none"
    with _cache_lock:
        cached = _cache.get(key)
    if cached is not None and not refresh:
        stored_at, result = cached
        ttl = FAILED_CHECK_CACHE_SECONDS if result["state"] == UNREACHABLE else STATUS_CACHE_SECONDS
        if time.monotonic() - stored_at < ttl:
            return result
    if refresh and settings is not None:
        with _cache_lock:
            _profile_cache.pop(key, None)
    result = _check(settings)
    with _cache_lock:
        _cache.clear()  # only the current settings' answer is worth keeping
        _cache[key] = (time.monotonic(), result)
    return result


# ---------------------------------------------------------------------------------------------
# Publishing: the caption in LinkedIn's text format, the image, the post
# ---------------------------------------------------------------------------------------------
MAX_COMMENTARY_CHARS = 3000  # LinkedIn's limit for a post's text
MAX_ALT_TEXT_CHARS = 4000
MAX_MEDIA_TITLE_CHARS = 200  # a video's title on the post (a YouTube title is at most 100)
IMAGE_READY_WAIT_SECONDS = 60  # how long LinkedIn may take to process an uploaded image
IMAGE_POLL_SECONDS = 2
IMAGE_UNREADABLE_WAIT_SECONDS = 8  # when the token may not read the image's status, wait this long instead

_sleep = time.sleep  # tests replace it
_clock = time.monotonic

# LinkedIn's post text ("little text format") gives these characters a meaning; written as plain text they must be
# escaped, or text such as "(Preview)" is cut off.
_RESERVED = re.compile(r"([\\|{}@\[\]()<>#*_~])")
_INLINE_HASHTAG = re.compile(r"(?:(?<=\s)|^)#(\w+)", re.MULTILINE)
_SHARE_URN = re.compile(r"urn:li:(?:share|ugcPost|activity):\d+")
_TOKEN_REFUSED = ("LinkedIn didn't accept the token. It may have expired: put a new one in backend/.env and restart "
                  "the backend.")


class PostMaybeSent(LinkedInError):
    """The request to create the post went out, but no answer came back (a timeout or a LinkedIn server error): the
    post may be on LinkedIn or not."""


class AlreadyPosted(LinkedInError):
    """LinkedIn refused the post as a duplicate of one already on the profile/page: an earlier try did post it."""

    def __init__(self, message: str, urn: str | None, status: int | None = None):
        super().__init__(message, status, "DUPLICATE_POST")
        self.urn = urn


def _escape(text: str) -> str:
    return _RESERVED.sub(r"\\\1", text)


def _hashtag(name: str) -> str:
    clean = re.sub(r"\W", "", name.strip().lstrip("#"))
    return f"{{hashtag|\\#|{_escape(clean)}}}" if clean else ""


def _caption_text(caption: str) -> str:
    """The caption, escaped, with any #Tag written in it as a real hashtag."""
    out, pos = [], 0
    for match in _INLINE_HASHTAG.finditer(caption):
        out.append(_escape(caption[pos:match.start()]))
        out.append(_hashtag(match.group(1)))
        pos = match.end()
    out.append(_escape(caption[pos:]))
    return "".join(out)


def plain_text(caption: str | None, hashtags: list[str] | None) -> str:
    """The post as people read it: the caption, a blank line, the hashtags (the same text Copy caption gives)."""
    tags = " ".join(f"#{t.strip().lstrip('#')}" for t in hashtags or [] if t and t.strip().lstrip("#"))
    return "\n\n".join(part for part in ((caption or "").strip(), tags) if part)


def commentary(caption: str | None, hashtags: list[str] | None) -> str:
    """The post's text in LinkedIn's format: the caption with reserved characters escaped, a blank line, then the
    hashtags as LinkedIn hashtags ({hashtag|\\#|Tag})."""
    tags = " ".join(t for t in (_hashtag(h) for h in hashtags or [] if h) if t)
    return "\n\n".join(part for part in (_caption_text((caption or "").strip()), tags) if part)


def post_url(urn: str) -> str:
    return f"https://www.linkedin.com/feed/update/{urn}/"


def wait_for_image(settings: LinkedInSettings, image_urn: str) -> None:
    """Waits until LinkedIn has processed the uploaded image (GET /rest/images/<urn> says AVAILABLE)."""
    url = f"{API}/rest/images/{quote(image_urn, safe='')}"
    deadline = _clock() + IMAGE_READY_WAIT_SECONDS
    while True:
        resp = call_again("GET", url, headers=rest_headers(settings))
        if resp.status_code == 200:
            state = str((resp.json() or {}).get("status") or "").upper()
            if state == "AVAILABLE":
                return
            if state == "PROCESSING_FAILED":
                raise LinkedInError("LinkedIn could not process the image.", 200, "PROCESSING_FAILED")
        elif resp.status_code == 403:
            # This token may not read images: give LinkedIn a few seconds instead.
            _sleep(IMAGE_UNREADABLE_WAIT_SECONDS)
            return
        elif resp.status_code == 401:
            raise LinkedInError(_TOKEN_REFUSED, 401)
        if _clock() >= deadline:
            raise LinkedInError("LinkedIn was still processing the image after a minute. Please try again.", None,
                                "IMAGE_TIMEOUT")
        _sleep(IMAGE_POLL_SECONDS)


def upload_image(settings: LinkedInSettings, owner_urn: str, data: bytes) -> str:
    """Uploads the image for a post by `owner_urn` and waits until LinkedIn has processed it; returns its
    urn:li:image. Nothing is posted yet."""
    resp = call_again(  # a repeat only leaves an unused upload slot on LinkedIn
        "POST",
        f"{API}/rest/images?action=initializeUpload",
        headers=rest_headers(settings),
        json={"initializeUploadRequest": {"owner": owner_urn}},
    )
    if resp.status_code == 401:
        raise LinkedInError(_TOKEN_REFUSED, 401)
    if resp.status_code != 200:
        message, code = _error_text(resp)
        raise LinkedInError(f"LinkedIn would not take the image: {message}", resp.status_code, code)
    value = (resp.json() or {}).get("value") or {}
    upload_url, image_urn = value.get("uploadUrl"), value.get("image")
    if not upload_url or not image_urn:
        raise LinkedInError("LinkedIn gave no place to upload the image.", resp.status_code)
    put = call_again("PUT", upload_url, data=data, headers={"Authorization": f"Bearer {settings.access_token}"},
                     timeout=60)
    if put.status_code not in (200, 201):
        message, code = _error_text(put)
        raise LinkedInError(f"LinkedIn did not accept the image upload: {message}", put.status_code, code)
    wait_for_image(settings, image_urn)
    return image_urn


def create_post(settings: LinkedInSettings, author_urn: str, text: str, media_urn: str, alt_text: str | None = None,
                *, title: str | None = None) -> str:
    """Creates the public post with the image (alt_text) or the video (title) (POST /rest/posts); returns the new
    post's URN (x-restli-id), which can be empty if LinkedIn left it out. PostMaybeSent when the answer didn't come
    back; AlreadyPosted for a duplicate."""
    media: dict[str, str] = {"id": media_urn}
    if alt_text is not None:
        media["altText"] = alt_text[:MAX_ALT_TEXT_CHARS]
    if title:
        media["title"] = title[:MAX_MEDIA_TITLE_CHARS]
    body = {
        "author": author_urn,
        "commentary": text,
        "visibility": "PUBLIC",
        "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []},
        "content": {"media": media},
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    try:
        resp = _session.request("POST", f"{API}/rest/posts", json=body, headers=rest_headers(settings),
                                timeout=TIMEOUT_SECONDS)
    except requests.ConnectTimeout as exc:  # never connected, so nothing was sent
        logger.warning("LinkedIn POST /rest/posts could not connect: %s", type(exc).__name__)
        raise LinkedInError("LinkedIn could not be reached. Please try again.") from exc
    except requests.RequestException as exc:
        logger.warning("LinkedIn POST /rest/posts got no answer: %s", type(exc).__name__)
        raise PostMaybeSent("LinkedIn didn't answer in time, so the app can't tell whether the post went out.") from exc
    if resp.status_code == 201:
        return str(resp.headers.get("x-restli-id") or "").strip()
    message, code = _error_text(resp)
    if resp.status_code >= 500:
        raise PostMaybeSent(f"LinkedIn had a problem ({resp.status_code}), so the app can't tell whether the post "
                            "went out.", resp.status_code, code)
    if resp.status_code == 422 and "duplicate" in message.lower():
        found = _SHARE_URN.search(message)
        raise AlreadyPosted("LinkedIn says this post is already there.", found.group(0) if found else None, 422)
    if resp.status_code == 401:
        raise LinkedInError(_TOKEN_REFUSED, 401, code)
    raise LinkedInError(f"LinkedIn refused the post: {message}", resp.status_code, code)


# ---------------------------------------------------------------------------------------------
# Videos: LinkedIn's Videos API takes the MP4 in parts, processes it, then a post can show it
# ---------------------------------------------------------------------------------------------
# LinkedIn's limits for a video post: an MP4 of 75 KB to 500 MB, 3 seconds to 30 minutes long.
MIN_VIDEO_BYTES = 75 * 1024
MAX_VIDEO_BYTES = 500 * 1024 * 1024
MIN_VIDEO_SECONDS = 3
MAX_VIDEO_SECONDS = 30 * 60
VIDEO_PART_TIMEOUT_SECONDS = 120  # one part is about 4 MB
VIDEO_READY_WAIT_SECONDS = 600  # how long LinkedIn may take to process an uploaded video
VIDEO_POLL_SECONDS = 5
VIDEO_UNREADABLE_WAIT_SECONDS = 30  # when the token may not read the video's status, wait this long instead
VIDEO_NOT_READY_WAIT_SECONDS = 300  # then, while LinkedIn says the video isn't ready, the post is tried again...
VIDEO_NOT_READY_RETRY_SECONDS = 15  # ...this often

_NOT_READY = re.compile(r"process|not (?:yet )?(?:ready|available)|waiting|upload", re.IGNORECASE)


def _put_part(url: str, data: bytes) -> str:
    """Uploads one part of the video to the address LinkedIn gave (signed; it needs no token) and returns the part's
    ETag, which finalizing the upload needs. A part that didn't arrive is sent again (call_again)."""
    try:
        put = call_again("PUT", url, data=data, headers={"Content-Type": "application/octet-stream"},
                         timeout=VIDEO_PART_TIMEOUT_SECONDS)
    except LinkedInError:
        raise LinkedInError("The video upload to LinkedIn stopped part-way. Please try again.") from None
    if put.status_code in (200, 201):
        etag = str(put.headers.get("ETag") or put.headers.get("etag") or "").strip()
        if not etag:
            raise LinkedInError("LinkedIn didn't confirm a part of the video upload.", put.status_code)
        return etag
    message, code = _error_text(put)
    if put.status_code == 401:
        raise LinkedInError(_TOKEN_REFUSED, 401, code)
    raise LinkedInError(f"LinkedIn did not accept the video upload: {message}", put.status_code, code)


def _video_status(settings: LinkedInSettings, video_urn: str) -> str | None:
    """LinkedIn's word for the uploaded video (WAITING_UPLOAD, PROCESSING, AVAILABLE, PROCESSING_FAILED); None when it
    can't be read."""
    try:
        resp = call_again("GET", f"{API}/rest/videos/{quote(video_urn, safe='')}", headers=rest_headers(settings))
    except LinkedInError:
        return None
    if resp.status_code != 200:
        return None
    return str((resp.json() or {}).get("status") or "").upper() or None


def _finalize_upload(settings: LinkedInSettings, video_urn: str, upload_token: str, etags: list[str]) -> None:
    """POST /rest/videos?action=finalizeUpload, tried again when the connection drops. If a repeat is refused because
    an earlier try did get through, the video's status tells (PROCESSING or AVAILABLE: it was finished)."""
    body = {"finalizeUploadRequest": {"video": video_urn, "uploadToken": upload_token, "uploadedPartIds": etags}}
    repeated = False
    for wait in (*RETRY_WAITS_SECONDS, None):
        try:
            done = call("POST", f"{API}/rest/videos?action=finalizeUpload", headers=rest_headers(settings), json=body)
        except LinkedInError:
            if wait is None:
                raise
            repeated = True
            _sleep(wait)
            continue
        if done.status_code in (200, 201, 204):
            return
        if done.status_code == 401:
            raise LinkedInError(_TOKEN_REFUSED, 401)
        if done.status_code >= 500 and wait is not None:
            repeated = True
            _sleep(wait)
            continue
        if repeated and _video_status(settings, video_urn) in ("PROCESSING", "AVAILABLE"):
            return
        message, code = _error_text(done)
        raise LinkedInError(f"LinkedIn did not finish the video upload: {message}", done.status_code, code)
    raise AssertionError("unreachable")


def wait_for_video(settings: LinkedInSettings, video_urn: str) -> None:
    """Waits until LinkedIn has processed the uploaded video (GET /rest/videos/<urn> says AVAILABLE). When the token
    may not read its status, it waits VIDEO_UNREADABLE_WAIT_SECONDS instead and create_video_post retries."""
    url = f"{API}/rest/videos/{quote(video_urn, safe='')}"
    deadline = _clock() + VIDEO_READY_WAIT_SECONDS
    last_state = None
    while True:
        resp = call_again("GET", url, headers=rest_headers(settings))
        if resp.status_code == 200:
            body = resp.json() or {}
            state = str(body.get("status") or "").upper()
            if state != last_state:
                logger.info("Video processing: LinkedIn says %s", state or "nothing")
                last_state = state
            if state == "AVAILABLE":
                return
            if state == "PROCESSING_FAILED":
                reason = str(body.get("processingFailureReason") or "").strip()
                raise LinkedInError(f"LinkedIn could not process the video{f' ({reason})' if reason else ''}.", 200,
                                    "PROCESSING_FAILED")
        elif resp.status_code == 403:
            logger.info("Video processing: this token may not read the video's status; waiting %d s, then posting",
                        VIDEO_UNREADABLE_WAIT_SECONDS)
            _sleep(VIDEO_UNREADABLE_WAIT_SECONDS)
            return
        elif resp.status_code == 401:
            raise LinkedInError(_TOKEN_REFUSED, 401)
        else:
            logger.info("Video processing: LinkedIn answered %s to the status check; asking again", resp.status_code)
        if _clock() >= deadline:
            raise LinkedInError("LinkedIn was still processing the video after 10 minutes. Please try again.", None,
                                "VIDEO_TIMEOUT")
        _sleep(VIDEO_POLL_SECONDS)


def upload_video(settings: LinkedInSettings, owner_urn: str, path, on_step=None) -> str:
    """Uploads the MP4 at `path` for a post by `owner_urn` and waits until LinkedIn has processed it; returns its
    urn:li:video. Nothing is posted yet. `on_step("processing")` is called once the upload is done.
    1. POST /rest/videos?action=initializeUpload with the size: LinkedIn answers where to PUT each part (byte ranges).
    2. PUT each part, keeping its ETag in order.
    3. POST /rest/videos?action=finalizeUpload with the ETags.
    4. Wait until LinkedIn says AVAILABLE (wait_for_video)."""
    size = path.stat().st_size
    resp = call_again(  # a repeat only leaves an unused upload slot on LinkedIn
        "POST",
        f"{API}/rest/videos?action=initializeUpload",
        headers=rest_headers(settings),
        json={"initializeUploadRequest": {"owner": owner_urn, "fileSizeBytes": size, "uploadCaptions": False,
                                          "uploadThumbnail": False}},
    )
    if resp.status_code == 401:
        raise LinkedInError(_TOKEN_REFUSED, 401)
    if resp.status_code != 200:
        message, code = _error_text(resp)
        raise LinkedInError(f"LinkedIn would not take the video: {message}", resp.status_code, code)
    value = (resp.json() or {}).get("value") or {}
    video_urn = value.get("video")
    parts = value.get("uploadInstructions") or []
    if not video_urn or not parts:
        raise LinkedInError("LinkedIn gave no place to upload the video.", resp.status_code)

    logger.info("Video upload: %.1f MB in %d part(s)", size / 1024 / 1024, len(parts))
    etags: list[str] = []
    with path.open("rb") as fh:
        ordered = sorted(parts, key=lambda p: int(p.get("firstByte") or 0))
        for number, part in enumerate(ordered, start=1):
            first, last = int(part.get("firstByte") or 0), int(part.get("lastByte") or 0)
            fh.seek(first)
            began = time.monotonic()
            etags.append(_put_part(str(part.get("uploadUrl") or ""), fh.read(last - first + 1)))
            logger.info("Video upload: part %d of %d sent in %.1f s", number, len(ordered), time.monotonic() - began)

    _finalize_upload(settings, video_urn, value.get("uploadToken") or "", etags)
    if on_step:
        on_step("processing")
    wait_for_video(settings, video_urn)
    return video_urn


def create_video_post(settings: LinkedInSettings, author_urn: str, text: str, video_urn: str, title: str) -> str:
    """create_post with the video. While LinkedIn answers that the video isn't ready yet (when its status couldn't be
    read, the app can't know), or the connection couldn't even be opened (nothing was sent), it tries again every
    VIDEO_NOT_READY_RETRY_SECONDS for up to VIDEO_NOT_READY_WAIT_SECONDS. An unanswered create is never repeated."""
    deadline = _clock() + VIDEO_NOT_READY_WAIT_SECONDS
    while True:
        try:
            return create_post(settings, author_urn, text, video_urn, title=title)
        except (PostMaybeSent, AlreadyPosted):
            raise
        except LinkedInError as exc:
            not_ready = exc.status in (400, 409, 422) and _NOT_READY.search(exc.message or "")
            not_connected = exc.status is None
            if not (not_ready or not_connected) or _clock() >= deadline:
                raise
            logger.info("Creating the post: %s; trying again in %d s",
                        "LinkedIn says the video isn't ready yet" if not_ready else "LinkedIn could not be reached",
                        VIDEO_NOT_READY_RETRY_SECONDS)
        _sleep(VIDEO_NOT_READY_RETRY_SECONDS)


# The posts LinkedIn's API can delete. An activity link (what LinkedIn's own "Copy link" usually gives) can't be.
_DELETABLE_URN = re.compile(r"urn:li:(?:share|ugcPost):\d+")


def deletable_urn(platform_post_id: str | None, link: str | None) -> str | None:
    """The ID LinkedIn's delete takes: the one the app recorded when it published the post, or a urn:li:share /
    urn:li:ugcPost in the link someone pasted with Mark as posted. None when there is none (posted by hand)."""
    for candidate in (platform_post_id, unquote(link or "")):
        found = _DELETABLE_URN.search(candidate or "")
        if found:
            return found.group(0)
    return None


def delete_post(settings: LinkedInSettings, urn: str) -> None:
    """Deletes the post on LinkedIn (DELETE /rest/posts/<urn>). LinkedIn answers 204 also for a post that is already
    deleted, so trying again is safe."""
    headers = {**rest_headers(settings), "X-RestLi-Method": "DELETE"}
    resp = call_again("DELETE", f"{API}/rest/posts/{quote(urn, safe='')}", headers=headers)
    if resp.status_code in (200, 204, 404):  # 404: it isn't there any more
        return
    message, code = _error_text(resp)
    if resp.status_code == 401:
        raise LinkedInError(_TOKEN_REFUSED, 401, code)
    if resp.status_code == 403:
        raise LinkedInError("LinkedIn didn't let the app delete it. The token in backend/.env may belong to a different "
                            f"account than the one that posted it. ({message})", 403, code)
    raise LinkedInError(f"LinkedIn didn't delete the post: {message}", resp.status_code, code)


def delete_published(platform_post_id: str | None, link: str | None) -> bool:
    """Deletes on LinkedIn a post the app knows the ID of (see deletable_urn). False when it knows none, so a person
    has to delete it on LinkedIn; LinkedInError when LinkedIn didn't delete it."""
    urn = deletable_urn(platform_post_id, link)
    if urn is None:
        return False
    settings = linkedin_settings()
    if settings is None:
        raise LinkedInError("LinkedIn isn't set up in backend/.env, so the app can't delete the post there.")
    try:
        delete_post(settings, urn)
    except LinkedInError as exc:
        if exc.status == 401:
            clear_cache()  # the Admin card and the Approved page then show the token's real state
        raise
    return True


def find_recent_post(settings: LinkedInSettings, text: str) -> str | None:
    """After an unanswered create: the URN of the page's recent post with exactly this text, if there is one. Only
    for a company page; a personal profile's posts can't be read with this app's permissions."""
    if not settings.posts_to_page:
        return None
    author = quote(settings.organization_urn, safe="")
    try:
        resp = call("GET", f"{API}/rest/posts?q=author&author={author}&count=10&sortBy=LAST_MODIFIED",
                    headers=rest_headers(settings))
    except LinkedInError:
        return None
    if resp.status_code != 200:
        return None
    for element in (resp.json() or {}).get("elements") or []:
        if str(element.get("commentary") or "").strip() == text.strip():
            return element.get("id") or None
    return None
