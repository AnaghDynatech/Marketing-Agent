"""LinkedIn posting: "Publish on LinkedIn" by anyone (app/linkedin_posting.py, the publish calls in app/linkedin.py
and POST /linkedin/posts/{id}/publish), the post's text in LinkedIn's format, a scheduled post publishing itself at its
time (app/scheduler.py), "Remove from LinkedIn" (Marketing Head, Director, Admin) and deleting a post that is on
LinkedIn.

No real database, network or LinkedIn: an in-memory SQLite database stands in for Postgres and LinkedIn is a fake.
"""
from __future__ import annotations

import contextlib
from datetime import datetime, timedelta, timezone

import pytest
import requests
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import linkedin, linkedin_posting, scheduler
from app.auth import CurrentUser, get_current_user
from app.db.models import (
    AuditLog,
    Base,
    Industry,
    Notification,
    Platform,
    Post,
    PostAttempt,
    PostPlatform,
    PostVersion,
    SelectedContent,
    User,
)
from app.routers import content as content_router
from app.routers import linkedin as linkedin_router
from app.workflow import ATTEMPT_SENDING, ATTEMPT_UNKNOWN, attempt_state
from linkedin_fakes import CLIENT, SECRET, TOKEN, FakeLinkedIn, FakeResponse, introspection, no_network  # noqa: F401

OWNER, MIRA, DEV, ADA = 7, 8, 9, 10  # user (wrote the post), marketing_head, director, admin
ROLES = {OWNER: "user", MIRA: "marketing_head", DEV: "director", ADA: "admin"}
NAMES = {OWNER: "Joydeep", MIRA: "Mira", DEV: "Dev", ADA: "Ada"}

CAPTION = "Copilot in Dynamics 365 (Preview) is here.\n\nTry it on your own data."
TAGS = ["#Dynamics365", "#Copilot"]
IMAGE = b"\x89PNG fake one-pager bytes"
IMAGE_URN = "urn:li:image:C4E10AQ"
POST_URN = "urn:li:share:7300000000000000000"
UPLOAD_PATH = "/dms-uploads/sp/abc123"


@pytest.fixture
def db(monkeypatch, tmp_path):
    """One approved post (id 1, by Joydeep, version 2 approved, Ready to post) with its image on disk."""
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

    for module in (linkedin_posting, content_router, scheduler):
        monkeypatch.setattr(module, "get_session", get_session)
    (tmp_path / "p1.png").write_bytes(IMAGE)
    monkeypatch.setattr(linkedin_posting, "resolve_generated_image_path", lambda link: tmp_path / link)
    with get_session() as s:
        s.add_all([Industry(id=1, name="IT"), Platform(id=1, name="LinkedIn", is_enabled=True, tone_rules={})])
        s.add_all([User(id=uid, email=f"{NAMES[uid].lower()}@example.com", name=NAMES[uid], role=role)
                   for uid, role in ROLES.items()])
        s.flush()
        s.add(Post(id=1, owner_id=OWNER, industry_id=1, status="Ready to post"))
        s.flush()
        s.add(PostPlatform(id=1, post_id=1, platform_id=1, status="Ready to post"))
        s.add(PostVersion(post_id=1, platform_id=1, version_number=2, caption=CAPTION, hashtags=TAGS,
                          image_link="p1.png", is_chosen=True, is_approved=True))
        s.add(SelectedContent(post_id=1, platform_id=1, version_number=2, caption=CAPTION, hashtags=TAGS,
                              image_text="Five things Copilot does for sales teams", image_link="p1.png"))
    return get_session


@pytest.fixture
def fake(monkeypatch):
    """LinkedIn with a ready token for Caren's personal profile; every publish step succeeds unless a test changes it."""
    fake = FakeLinkedIn()
    monkeypatch.setattr(linkedin, "_session", fake)
    monkeypatch.setattr(linkedin, "_sleep", lambda seconds: fake.calls.append(("SLEEP", str(seconds), {})))
    for name in ("LINKEDIN_ORGANIZATION_ID", "LINKEDIN_API_VERSION"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LINKEDIN_ACCESS_TOKEN", TOKEN)
    monkeypatch.setenv("LINKEDIN_CLIENT_ID", CLIENT)
    monkeypatch.setenv("LINKEDIN_CLIENT_SECRET", SECRET)
    fake.on("POST", "/oauth/v2/introspectToken", introspection(30))
    fake.on("GET", "/v2/me", FakeResponse(200, {"id": "782bbtaQ", "localizedFirstName": "Caren",
                                                 "localizedLastName": "Francis", "vanityName": "caren-francis"}))
    fake.on("POST", "/rest/images", FakeResponse(200, {"value": {
        "uploadUrl": f"https://www.linkedin.com{UPLOAD_PATH}?ca=vector_feedshare", "image": IMAGE_URN}}))
    fake.on("PUT", UPLOAD_PATH, FakeResponse(201))
    fake.on("GET", "/rest/images/urn%3Ali%3Aimage%3AC4E10AQ", FakeResponse(200, {"status": "AVAILABLE"}))
    fake.on("POST", "/rest/posts", FakeResponse(201, headers={"x-restli-id": POST_URN}))
    linkedin.clear_cache()
    yield fake
    linkedin.clear_cache()


@pytest.fixture
def api(db, fake):
    """`api(user_id)`: a client signed in as that person."""
    app = FastAPI()
    app.include_router(linkedin_router.router)
    app.include_router(content_router.router)
    client = TestClient(app)

    def as_user(user_id: int) -> TestClient:
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            user_id, f"{NAMES[user_id].lower()}@example.com", NAMES[user_id], ROLES[user_id])
        return client

    return as_user


def publish(api, user_id=MIRA, **body):
    return api(user_id).post("/linkedin/posts/1/publish", json=body)


def platform_row(db) -> tuple:
    with db() as s:
        pp = s.get(PostPlatform, 1)
        return pp.status, pp.posted_by_id, pp.post_url, pp.platform_post_id


def attempts(db) -> list[tuple]:
    with db() as s:
        return [(a.state, a.response_code, a.error_type, a.platform_post_id)
                for a in s.query(PostAttempt).order_by(PostAttempt.id)]


def audit(db) -> list[str]:
    with db() as s:
        return [a.action for a in s.query(AuditLog).order_by(AuditLog.id)]


# ---------------------------------------------------------------------------------------------
# The post's text in LinkedIn's format
# ---------------------------------------------------------------------------------------------
def test_reserved_characters_are_escaped_and_hashtags_become_linkedin_hashtags():
    text = linkedin.commentary("Copilot (Preview) is here #AI_Agents.\nSee [docs] @MS ~ *now*", ["#Dynamics365", "Power_Platform"])
    assert text == ("Copilot \\(Preview\\) is here {hashtag|\\#|AI\\_Agents}.\nSee \\[docs\\] \\@MS \\~ \\*now\\*"
                    "\n\n{hashtag|\\#|Dynamics365} {hashtag|\\#|Power\\_Platform}")


def test_a_hash_inside_a_word_or_a_link_stays_plain_text():
    assert linkedin.commentary("C# and https://x.com/a#b", []) == "C\\# and https://x.com/a\\#b"


def test_the_plain_text_is_what_copy_caption_gives():
    assert linkedin.plain_text(" Hello ", ["#A", "B", " "]) == "Hello\n\n#A #B"
    assert linkedin.plain_text("Hello", []) == "Hello"


def test_a_sending_attempt_older_than_five_minutes_counts_as_unknown():
    now = datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc)
    assert attempt_state(ATTEMPT_SENDING, now - timedelta(minutes=2), now) == ATTEMPT_SENDING
    assert attempt_state(ATTEMPT_SENDING, now - timedelta(minutes=6), now) == ATTEMPT_UNKNOWN
    assert attempt_state(ATTEMPT_SENDING, (now - timedelta(minutes=6)).replace(tzinfo=None), now) == ATTEMPT_UNKNOWN
    assert attempt_state("Rejected", None, now) == "Rejected"


# ---------------------------------------------------------------------------------------------
# The happy path
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("user_id", [MIRA, DEV, ADA])
def test_someone_publishes_it_and_it_becomes_posted(api, db, fake, user_id):
    resp = publish(api, user_id)
    assert resp.status_code == 200, resp.text
    url = f"https://www.linkedin.com/feed/update/{POST_URN}/"
    assert resp.json() == {"state": "posted", "message": "Posted on LinkedIn.", "post_url": url}
    assert platform_row(db) == ("Posted", user_id, url, POST_URN)
    assert attempts(db) == [("Posted", 201, None, POST_URN)]
    assert audit(db) == ["publish_post"]
    with db() as s:
        notes = [(n.user_id, n.type, n.message) for n in s.query(Notification)]
    assert notes == [(OWNER, "post_posted", f'{NAMES[user_id]} published "post #1" on LinkedIn.')]


def test_the_image_is_uploaded_then_the_post_is_created_as_the_profile(api, fake):
    publish(api)
    calls = [(m, url.split("linkedin.com", 1)[1].split("?")[0], kw) for m, url, kw in fake.calls if m != "SLEEP"]
    assert [(m, p) for m, p, _ in calls] == [
        ("POST", "/oauth/v2/introspectToken"),
        ("GET", "/v2/me"),
        ("POST", "/rest/images"),
        ("PUT", UPLOAD_PATH),
        ("GET", "/rest/images/urn%3Ali%3Aimage%3AC4E10AQ"),
        ("POST", "/rest/posts"),
    ]
    _, _, init = calls[2]
    assert init["json"] == {"initializeUploadRequest": {"owner": "urn:li:person:782bbtaQ"}}
    _, _, put = calls[3]
    assert put["data"] == IMAGE and put["headers"] == {"Authorization": f"Bearer {TOKEN}"}
    _, _, create = calls[5]
    assert create["headers"]["Linkedin-Version"] == linkedin.DEFAULT_API_VERSION
    assert create["headers"]["X-Restli-Protocol-Version"] == "2.0.0"
    assert create["json"] == {
        "author": "urn:li:person:782bbtaQ",
        "commentary": "Copilot in Dynamics 365 \\(Preview\\) is here.\n\nTry it on your own data."
                      "\n\n{hashtag|\\#|Dynamics365} {hashtag|\\#|Copilot}",
        "visibility": "PUBLIC",
        "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []},
        "content": {"media": {"id": IMAGE_URN, "altText": "Five things Copilot does for sales teams"}},
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }


def test_it_waits_while_linkedin_processes_the_image(api, db, fake):
    answers = iter([FakeResponse(200, {"status": "WAITING_UPLOAD"}), FakeResponse(200, {"status": "PROCESSING"}),
                    FakeResponse(200, {"status": "AVAILABLE"})])
    fake.on("GET", "/rest/images/urn%3Ali%3Aimage%3AC4E10AQ", lambda url, kw: next(answers))
    assert publish(api).json()["state"] == "posted"
    assert [c[1] for c in fake.calls if c[0] == "SLEEP"] == [str(linkedin.IMAGE_POLL_SECONDS)] * 2


def test_a_token_that_may_not_read_images_waits_a_few_seconds_instead(api, fake):
    fake.on("GET", "/rest/images/urn%3Ali%3Aimage%3AC4E10AQ", FakeResponse(403, {"message": "Not enough permissions"}))
    assert publish(api).json()["state"] == "posted"
    assert [c[1] for c in fake.calls if c[0] == "SLEEP"] == [str(linkedin.IMAGE_UNREADABLE_WAIT_SECONDS)]


def test_the_approved_list_shows_the_latest_try(api, db):
    assert api(OWNER).get("/content/selected").json()[0]["publish_attempt"] is None
    publish(api)
    item = api(OWNER).get("/content/selected").json()[0]
    assert item["status"] == "Posted" and item["publish_attempt"]["state"] == "Posted"


# ---------------------------------------------------------------------------------------------
# Refused before anything is sent
# ---------------------------------------------------------------------------------------------
def test_a_user_may_publish_too_and_isnt_told_about_their_own_post(api, db, fake):
    resp = publish(api, OWNER)
    assert resp.status_code == 200 and resp.json()["state"] == "posted"
    assert platform_row(db)[:2] == ("Posted", OWNER)
    with db() as s:
        assert s.query(Notification).count() == 0
        assert s.query(AuditLog).one().details["title"] == "post #1"


def test_not_set_up_names_what_is_missing(api, db, fake, monkeypatch):
    monkeypatch.delenv("LINKEDIN_ACCESS_TOKEN")
    resp = publish(api)
    assert resp.status_code == 409 and "LINKEDIN_ACCESS_TOKEN" in resp.json()["detail"]
    assert fake.calls == [] and attempts(db) == []


def test_an_expired_token_is_refused_with_what_to_do(api, db, fake):
    fake.on("POST", "/oauth/v2/introspectToken", introspection(-1, active=False, status="expired"))
    resp = publish(api)
    assert resp.status_code == 409 and "expired" in resp.json()["detail"]
    assert attempts(db) == []


def _change(db, **values):
    with db() as s:
        for model, key, attrs in values.values():
            row = s.get(model, key) if key is not None else s.query(model).one()
            for name, value in attrs.items():
                setattr(row, name, value)


@pytest.mark.parametrize(
    "change, detail",
    [
        ({"pp": (PostPlatform, 1, {"status": "Director approval"})}, "Only a post the Director has approved"),
        ({"pp": (PostPlatform, 1, {"status": "Posted", "posted_at": datetime.now(timezone.utc)})}, "already posted"),
        ({"sc": (SelectedContent, None, {"image_link": None})}, "Generate the image first"),
        ({"sc": (SelectedContent, None, {"image_link": "gone.png"})}, "image file is missing"),
        ({"sc": (SelectedContent, None, {"caption": "x" * 3001})}, "longer than LinkedIn allows"),
        ({"v": (PostVersion, None, {"is_approved": False})}, "no approved version"),
    ],
)
def test_a_post_that_cant_be_published_is_refused_and_linkedin_is_not_asked(api, db, fake, change, detail):
    _change(db, **change)
    resp = publish(api)
    assert resp.status_code == 409 and detail in resp.json()["detail"]
    assert "/rest/images" not in fake.paths() and attempts(db) == []


def test_while_one_try_is_sending_another_is_refused(api, db, fake):
    with db() as s:
        s.add(PostAttempt(post_platform_id=1, state="Sending", attempted_at=datetime.now(timezone.utc)))
    resp = publish(api)
    assert resp.status_code == 409 and "right now" in resp.json()["detail"]
    assert "/rest/images" not in fake.paths()


# ---------------------------------------------------------------------------------------------
# LinkedIn refuses: nothing posted, it can be tried again
# ---------------------------------------------------------------------------------------------
def test_linkedin_refusing_the_post_leaves_it_ready_and_it_can_be_tried_again(api, db, fake):
    fake.on("POST", "/rest/posts", FakeResponse(422, {"message": "Invalid commentary", "status": 422}))
    body = publish(api).json()
    assert body == {"state": "rejected", "message": "LinkedIn refused the post: Invalid commentary", "post_url": None}
    assert platform_row(db) == ("Ready to post", None, None, None)
    assert attempts(db) == [("Rejected", 422, "post", None)]
    assert audit(db) == ["publish_post_failed"]

    fake.on("POST", "/rest/posts", FakeResponse(201, headers={"x-restli-id": POST_URN}))
    assert publish(api).json()["state"] == "posted"
    assert [a[0] for a in attempts(db)] == ["Rejected", "Posted"]


def test_a_refused_token_says_to_replace_it_and_the_status_is_asked_again(api, db, fake):
    fake.on("POST", "/rest/posts", FakeResponse(401, {"message": "Invalid access token", "status": 401}))
    body = publish(api).json()
    assert body["state"] == "rejected" and "put a new one in backend/.env" in body["message"]
    assert linkedin._cache == {}


def test_an_image_linkedin_wont_take_stops_before_the_post(api, db, fake):
    fake.on("POST", "/rest/images", FakeResponse(400, {"message": "Owner is invalid", "status": 400}))
    body = publish(api).json()
    assert body["state"] == "rejected" and body["message"] == "LinkedIn would not take the image: Owner is invalid"
    assert "/rest/posts" not in fake.paths()
    assert attempts(db) == [("Rejected", 400, "image", None)]


def test_a_dropped_connection_while_uploading_the_image_is_tried_again(api, db, fake):
    drops = {"POST": 1, "PUT": 1}

    def dropping(answer):
        def respond(url, kwargs):
            method = "PUT" if url.endswith(UPLOAD_PATH + "?ca=vector_feedshare") else "POST"
            if drops[method]:
                drops[method] -= 1
                raise requests.ConnectionError("Connection reset by peer")
            return answer
        return respond

    fake.on("POST", "/rest/images", dropping(FakeResponse(200, {"value": {
        "uploadUrl": f"https://www.linkedin.com{UPLOAD_PATH}?ca=vector_feedshare", "image": IMAGE_URN}})))
    fake.on("PUT", UPLOAD_PATH, dropping(FakeResponse(201)))
    assert publish(api).json()["state"] == "posted"
    methods = [m for m, url, _ in fake.calls if m == "SLEEP" or "/rest/images" in url or UPLOAD_PATH in url
               or url.endswith("/rest/posts")]
    assert methods == ["POST", "SLEEP", "POST", "PUT", "SLEEP", "PUT", "GET", "POST"]


def test_an_image_linkedin_cant_process_is_rejected(api, db, fake):
    fake.on("GET", "/rest/images/urn%3Ali%3Aimage%3AC4E10AQ", FakeResponse(200, {"status": "PROCESSING_FAILED"}))
    assert publish(api).json() == {"state": "rejected", "message": "LinkedIn could not process the image.",
                                   "post_url": None}


def test_a_duplicate_means_an_earlier_try_did_post_it(api, db, fake):
    fake.on("POST", "/rest/posts", FakeResponse(422, {
        "message": "Content is a duplicate of urn:li:share:7299999999999999999", "status": 422}))
    body = publish(api).json()
    assert body["state"] == "posted" and body["post_url"].endswith("urn:li:share:7299999999999999999/")
    assert platform_row(db)[0] == "Posted"


# ---------------------------------------------------------------------------------------------
# No answer: it may be on LinkedIn, so a person checks before it is tried again
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("answer", [requests.ReadTimeout("read timed out"), FakeResponse(503, {"message": "busy"})])
def test_no_answer_to_the_create_is_unknown_and_needs_a_person_to_check(api, db, fake, answer):
    fake.on("POST", "/rest/posts", answer)
    body = publish(api).json()
    assert body["state"] == "unknown" and "Check the profile" in body["message"]
    assert platform_row(db) == ("Ready to post", None, None, None)
    assert attempts(db)[0][0] == "Unknown"
    assert audit(db) == ["publish_post_unknown"]
    assert api(OWNER).get("/content/selected").json()[0]["publish_attempt"]["state"] == "Unknown"

    again = publish(api)
    assert again.status_code == 409 and "may have posted it" in again.json()["detail"]

    fake.on("POST", "/rest/posts", FakeResponse(201, headers={"x-restli-id": POST_URN}))
    assert publish(api, confirm_not_posted=True).json()["state"] == "posted"


def test_a_create_that_never_connected_is_rejected_not_unknown(api, db, fake):
    fake.on("POST", "/rest/posts", requests.ConnectTimeout("connect timed out"))
    assert publish(api).json()["state"] == "rejected"


def test_a_sending_try_the_app_never_finished_counts_as_unknown(api, db, fake):
    with db() as s:
        s.add(PostAttempt(post_platform_id=1, state="Sending",
                          attempted_at=datetime.now(timezone.utc) - timedelta(minutes=10)))
    assert "may have posted it" in publish(api).json()["detail"]
    assert publish(api, confirm_not_posted=True).json()["state"] == "posted"


# ---------------------------------------------------------------------------------------------
# A company page (LINKEDIN_ORGANIZATION_ID set)
# ---------------------------------------------------------------------------------------------
def test_on_a_company_page_an_unanswered_create_is_found_on_the_page(api, db, fake, monkeypatch):
    monkeypatch.setenv("LINKEDIN_ORGANIZATION_ID", "2414183")
    fake.on("POST", "/oauth/v2/introspectToken", introspection(30, scope="w_organization_social,r_organization_social"))
    text = linkedin.commentary(CAPTION, TAGS)
    fake.on("GET", "/rest/posts", FakeResponse(200, {"elements": [{"id": "urn:li:share:1", "commentary": "older"},
                                                                  {"id": POST_URN, "commentary": text}]}))
    fake.on("POST", "/rest/posts", requests.ReadTimeout("read timed out"))
    body = publish(api).json()
    assert body["state"] == "posted" and body["post_url"].endswith(f"{POST_URN}/")
    init = next(kw for m, url, kw in fake.calls if m == "POST" and "/rest/images" in url)
    assert init["json"] == {"initializeUploadRequest": {"owner": "urn:li:organization:2414183"}}
    assert "/v2/me" not in fake.paths()


def test_the_status_links_the_profile(fake):
    assert linkedin.status()["profile_url"] == "https://www.linkedin.com/in/caren-francis/"


# ---------------------------------------------------------------------------------------------
# Stage 3: at its scheduled time
# ---------------------------------------------------------------------------------------------
def schedule(db, by: int, minutes_ago: float = 1) -> datetime:
    when = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    with db() as s:
        pp = s.get(PostPlatform, 1)
        pp.status, pp.scheduled_for, pp.scheduled_by_id = "Scheduled", when, by
        s.get(Post, 1).status = "Scheduled"
    return when


def notes(db) -> list[tuple]:
    with db() as s:
        return [(n.user_id, n.type, n.message) for n in s.query(Notification).order_by(Notification.id)]


def reminder(when: datetime, reason: str = "") -> str:
    return f"{scheduler.due_message(None, 'LinkedIn', when)} {reason}".strip()


@pytest.mark.parametrize("by", [OWNER, MIRA, DEV, ADA])
def test_a_scheduled_post_publishes_itself_whoever_scheduled_it(db, fake, by):
    schedule(db, by)
    assert scheduler.notify_due_posts() == 1
    assert platform_row(db)[:2] == ("Posted", by)
    message = '"post #1" was posted on LinkedIn at its scheduled time.'
    assert notes(db) == [(u, "post_posted", message) for u in dict.fromkeys((by, OWNER))]
    with db() as s:
        assert s.query(AuditLog).one().details["scheduled"] is True

    calls = len(fake.calls)
    assert scheduler.notify_due_posts() == 0  # handled once
    assert len(fake.calls) == calls


def test_more_than_ten_minutes_late_a_person_posts_it(db, fake):
    when = schedule(db, MIRA, minutes_ago=30)
    scheduler.notify_due_posts()
    reason = "The app was off at the scheduled time, so it didn't post it by itself."
    assert notes(db) == [(MIRA, "post_due", reminder(when, reason)), (OWNER, "post_due", reminder(when, reason))]
    assert "/rest/images" not in fake.paths()


def test_with_an_expired_token_the_reminder_says_so(db, fake):
    fake.on("POST", "/oauth/v2/introspectToken", introspection(-1, active=False, status="expired"))
    when = schedule(db, MIRA)
    scheduler.notify_due_posts()
    message = notes(db)[0][2]
    assert message.startswith(reminder(when)) and "The LinkedIn token has expired" in message
    assert "/rest/images" not in fake.paths()


def test_with_linkedin_not_set_up_it_is_todays_reminder(db, fake, monkeypatch):
    monkeypatch.delenv("LINKEDIN_ACCESS_TOKEN")
    when = schedule(db, MIRA)
    scheduler.notify_due_posts()
    assert notes(db) == [(MIRA, "post_due", reminder(when)), (OWNER, "post_due", reminder(when))]
    assert fake.calls == []


def test_when_linkedin_refuses_the_reminder_gives_its_reason_and_the_post_stays_scheduled(db, fake):
    fake.on("POST", "/rest/posts", FakeResponse(422, {"message": "Invalid commentary", "status": 422}))
    when = schedule(db, MIRA)
    scheduler.notify_due_posts()
    reason = "The app couldn't post it by itself. LinkedIn refused the post: Invalid commentary"
    assert notes(db)[0] == (MIRA, "post_due", reminder(when, reason))
    assert platform_row(db)[0] == "Scheduled"


def test_when_linkedin_doesnt_confirm_the_reminder_says_to_check_first(db, fake):
    fake.on("POST", "/rest/posts", requests.ReadTimeout("read timed out"))
    schedule(db, MIRA)
    scheduler.notify_due_posts()
    assert "didn't confirm it. Check LinkedIn first" in notes(db)[0][2]


def test_a_post_not_due_yet_is_left_alone(db, fake):
    schedule(db, MIRA, minutes_ago=-30)
    assert scheduler.notify_due_posts() == 0
    assert notes(db) == [] and fake.calls == []


def test_the_approved_list_says_whether_a_schedule_publishes_itself(api, db):
    schedule(db, MIRA, minutes_ago=-30)
    item = api(OWNER).get("/content/selected").json()[0]
    assert (item["scheduled_by"], item["auto_publish"]) == ("Mira", True)
    schedule(db, OWNER, minutes_ago=-30)
    item = api(OWNER).get("/content/selected").json()[0]
    assert (item["scheduled_by"], item["auto_publish"]) == ("Joydeep", True)


def test_without_linkedin_set_up_a_schedule_only_brings_a_reminder(api, db, monkeypatch):
    monkeypatch.delenv("LINKEDIN_ACCESS_TOKEN")
    schedule(db, OWNER, minutes_ago=-30)
    assert api(OWNER).get("/content/selected").json()[0]["auto_publish"] is False


# ---------------------------------------------------------------------------------------------
# Remove from LinkedIn, and deleting a post that is on LinkedIn
# ---------------------------------------------------------------------------------------------
DELETE_PATH = "/rest/posts/urn%3Ali%3Ashare%3A7300000000000000000"


def posted(db, *, by=MIRA, urn: str | None = POST_URN, url: str | None = None, scheduled=True) -> None:
    """The post as LinkedIn has it: Posted, with what the app knows of it."""
    with db() as s:
        pp = s.get(PostPlatform, 1)
        pp.status, pp.posted_at, pp.posted_by_id = "Posted", datetime.now(timezone.utc), by
        pp.platform_post_id = urn
        pp.post_url = url if url is not None else (linkedin.post_url(urn) if urn else None)
        if scheduled:
            pp.scheduled_for, pp.scheduled_by_id = datetime.now(timezone.utc) - timedelta(hours=1), by
            pp.due_notified_at = datetime.now(timezone.utc)
        s.get(Post, 1).status = "Posted"
        s.add(PostAttempt(post_platform_id=1, state="Posted", response_code=201, platform_post_id=urn))


def remove(api, user_id=MIRA, **body):
    return api(user_id).post("/linkedin/posts/1/remove", json=body)


def schedule_columns(db) -> tuple:
    with db() as s:
        pp = s.get(PostPlatform, 1)
        return pp.scheduled_for, pp.scheduled_by_id, pp.due_notified_at


@pytest.mark.parametrize("user_id", [MIRA, DEV, ADA])
def test_marketing_director_or_admin_remove_it_and_it_is_ready_to_post_again(api, db, fake, user_id):
    posted(db)
    fake.on("DELETE", DELETE_PATH, FakeResponse(204))
    resp = remove(api, user_id)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"state": "removed", "message": "Removed from LinkedIn. It's back in Ready to post."}
    assert platform_row(db) == ("Ready to post", None, None, None)
    assert schedule_columns(db) == (None, None, None)
    with db() as s:
        assert s.get(Post, 1).status == "Ready to post"
    deletes = [(m, kw["headers"]) for m, url, kw in fake.calls if m == "DELETE"]
    assert len(deletes) == 1 and deletes[0][1]["X-RestLi-Method"] == "DELETE"
    with db() as s:
        log = s.query(AuditLog).one()
        assert (log.action, log.user_id) == ("remove_from_linkedin", user_id)
        assert log.details["deleted_urn"] == POST_URN and log.details["removed_on_linkedin"] is True
        assert log.details["title"] == "post #1"
    expected = [u for u in dict.fromkeys((OWNER, MIRA)) if u != user_id]
    assert notes(db) == [(u, "post_removed", f'{NAMES[user_id]} removed "post #1" from LinkedIn. It\'s back in '
                                             "Ready to post.") for u in expected]


def test_after_removing_it_can_be_published_again(api, db, fake):
    posted(db)
    fake.on("DELETE", DELETE_PATH, FakeResponse(204))
    remove(api)
    resp = publish(api, OWNER)
    assert resp.json()["state"] == "posted"
    assert platform_row(db)[:2] == ("Posted", OWNER)


def test_a_user_may_not_remove_it(api, db, fake):
    posted(db)
    resp = remove(api, OWNER)
    assert resp.status_code == 403
    assert platform_row(db)[0] == "Posted" and "DELETE" not in [m for m, _, _ in fake.calls]


def test_a_post_that_isnt_posted_has_nothing_to_remove(api, db, fake):
    resp = remove(api)
    assert resp.status_code == 409 and "isn't marked as posted" in resp.json()["detail"]
    assert fake.calls == []


@pytest.mark.parametrize("status, words", [(403, "different account"), (401, "new one in backend/.env"),
                                           (500, "didn't delete the post")])
def test_when_linkedin_doesnt_delete_it_nothing_changes(api, db, fake, status, words):
    posted(db)
    fake.on("DELETE", DELETE_PATH, FakeResponse(status, {"message": "Not allowed"}))
    resp = remove(api)
    assert resp.status_code == 502 and words in resp.json()["detail"]
    assert platform_row(db) == ("Posted", MIRA, linkedin.post_url(POST_URN), POST_URN)
    with db() as s:
        assert s.query(AuditLog).count() == 0


def test_a_post_already_gone_from_linkedin_is_removed_all_the_same(api, db, fake):
    posted(db)
    fake.on("DELETE", DELETE_PATH, FakeResponse(404, {"message": "Not found"}))
    assert remove(api).json()["state"] == "removed"
    assert platform_row(db)[0] == "Ready to post"


def test_a_post_marked_posted_with_a_share_link_is_deleted_on_linkedin(api, db, fake):
    posted(db, by=OWNER, urn=None, url="https://www.linkedin.com/feed/update/urn%3Ali%3Ashare%3A7300000000000000000/")
    fake.on("DELETE", DELETE_PATH, FakeResponse(204))
    assert api(OWNER).get("/content/selected").json()[0]["removable_on_linkedin"] is True
    assert remove(api).json()["state"] == "removed"
    assert DELETE_PATH in fake.paths()


def test_a_post_posted_by_hand_only_moves_back_when_asked(api, db, fake):
    posted(db, by=OWNER, urn=None, url="https://www.linkedin.com/posts/caren-francis_copilot-activity-7300000000000000001-abcd")
    assert api(OWNER).get("/content/selected").json()[0]["removable_on_linkedin"] is False
    resp = remove(api)
    assert resp.status_code == 409 and "Delete it on LinkedIn yourself" in resp.json()["detail"]
    assert platform_row(db)[0] == "Posted"
    resp = remove(api, app_only=True)
    assert resp.json()["state"] == "moved_back"
    assert platform_row(db)[0] == "Ready to post"
    assert fake.calls == []
    with db() as s:
        assert s.query(AuditLog).one().details["removed_on_linkedin"] is False
    assert notes(db) == [(OWNER, "post_removed", 'Mira moved "post #1" back to Ready to post. It was posted by hand, '
                                                 "so it has to be deleted on LinkedIn by hand.")]


def test_linkedin_calling_a_new_post_a_copy_of_the_removed_one_isnt_marked_posted(api, db, fake):
    posted(db)
    fake.on("DELETE", DELETE_PATH, FakeResponse(204))
    remove(api)
    fake.on("POST", "/rest/posts", FakeResponse(422, {"message": f"Content is a duplicate of {POST_URN}"}))
    resp = publish(api)
    assert resp.json()["state"] == "rejected"
    assert "copy of the post that was removed" in resp.json()["message"]
    assert platform_row(db)[0] == "Ready to post"


def delete(api, user_id=MIRA):
    return api(user_id).delete("/content/posts/1")


def test_anyone_can_delete_a_post_that_isnt_on_linkedin_with_its_tries(api, db, fake):
    with db() as s:
        s.add(PostAttempt(post_platform_id=1, state="Rejected", response_code=422))
    assert delete(api, OWNER).status_code == 204
    with db() as s:
        assert s.get(Post, 1) is None and s.query(PostAttempt).count() == 0
        details = s.query(AuditLog).one().details
    assert details["title"] == "post #1" and details["was_on_linkedin"] is False
    assert fake.calls == []


def test_a_user_may_not_delete_a_post_that_is_on_linkedin(api, db, fake):
    posted(db)
    resp = delete(api, OWNER)
    assert resp.status_code == 403 and "Marketing Head, Director or Admin" in resp.json()["detail"]
    with db() as s:
        assert s.get(Post, 1) is not None


@pytest.mark.parametrize("user_id", [MIRA, DEV, ADA])
def test_deleting_a_post_on_linkedin_deletes_it_there_first(api, db, fake, user_id):
    posted(db)
    fake.on("DELETE", DELETE_PATH, FakeResponse(204))
    assert delete(api, user_id).status_code == 204
    assert DELETE_PATH in fake.paths()
    with db() as s:
        assert s.get(Post, 1) is None
        assert s.query(AuditLog).one().details["deleted_on_linkedin"] == [POST_URN]


def test_when_linkedin_doesnt_delete_it_the_post_stays(api, db, fake):
    posted(db)
    fake.on("DELETE", DELETE_PATH, FakeResponse(403, {"message": "Not allowed"}))
    resp = delete(api)
    assert resp.status_code == 502 and resp.json()["detail"].startswith("The post wasn't deleted")
    with db() as s:
        assert s.get(Post, 1) is not None and s.query(PostAttempt).count() == 1


def test_a_post_posted_by_hand_is_deleted_in_the_app_only(api, db, fake):
    posted(db, urn=None, url="https://www.linkedin.com/posts/x-activity-7300000000000000001-abcd")
    assert delete(api).status_code == 204
    assert fake.calls == []
    with db() as s:
        details = s.query(AuditLog).one().details
    assert details["was_on_linkedin"] is True and details["deleted_on_linkedin"] == []


def test_the_content_list_says_whether_a_post_is_on_linkedin(api, db, fake):
    first = api(OWNER).get("/content/posts").json()[0]
    assert (first["on_linkedin"], first["removable_on_linkedin"]) == (False, False)
    posted(db)
    first = api(OWNER).get("/content/posts").json()[0]
    assert (first["on_linkedin"], first["removable_on_linkedin"]) == (True, True)
