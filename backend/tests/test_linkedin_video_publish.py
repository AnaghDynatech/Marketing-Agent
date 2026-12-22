"""Posting a saved video on LinkedIn from the app (app/linkedin_video_posting.py, the video calls in app/linkedin.py and
POST/GET /videos/saved/{id}/publish): the upload in parts, LinkedIn's processing, the post; a scheduled video posting
itself at its time (app/scheduler.py); "Remove from LinkedIn" (Marketing Head, Director, Admin) and deleting a saved
video that is on LinkedIn.

No real database, network or LinkedIn: an in-memory SQLite database stands in for Postgres, LinkedIn is a fake and the
background upload runs at once.
"""
from __future__ import annotations

import contextlib
import logging
from datetime import datetime, timedelta, timezone

import pytest
import requests
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import activity, linkedin, scheduler, video_saves
from app import linkedin_video_posting as video_posting
from app.auth import CurrentUser, get_current_user
from app.db.models import (
    AuditLog,
    Base,
    Industry,
    Notification,
    Platform,
    SavedVideo,
    User,
    Video,
    VideoPostAttempt,
    VideoReview,
)
from app.routers import videos as videos_router
from linkedin_fakes import CLIENT, SECRET, TOKEN, FakeLinkedIn, FakeResponse, introspection, no_network  # noqa: F401

JOY, MIRA, DEV, ADA, SAM = 7, 8, 9, 10, 11  # user (saved the video), marketing_head, director, admin, user
ROLES = {JOY: "user", MIRA: "marketing_head", DEV: "director", ADA: "admin", SAM: "user"}
NAMES = {JOY: "Joydeep", MIRA: "Mira", DEV: "Dev", ADA: "Ada", SAM: "Sam"}

TITLE = "Supplier Engagement in Dynamics 365"
CAPTION = "Supplier confirmations in one workspace (Preview).\n\n#Dynamics365 #SupplyChain"
MP4 = bytes(range(256)) * 400  # 102,400 bytes: over LinkedIn's 75 KB minimum
SPLIT = 65536  # LinkedIn's upload instructions: two parts
VIDEO_URN = "urn:li:video:C5F10AQ"
VIDEO_PATH = "/rest/videos/urn%3Ali%3Avideo%3AC5F10AQ"
POST_URN = "urn:li:share:7300000000000000001"
POST_PATH = "/rest/posts/urn%3Ali%3Ashare%3A7300000000000000001"
PARTS = ("/dms-uploads/vid/part0", "/dms-uploads/vid/part1")


@pytest.fixture
def db(monkeypatch, tmp_path):
    """Saved video 30 (Joydeep saved it; its caption approved by the Director, ready to post) with its MP4 on disk."""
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

    for module in (video_posting, videos_router, scheduler):
        monkeypatch.setattr(module, "get_session", get_session)
    (tmp_path / "v30.mp4").write_bytes(MP4)
    monkeypatch.setattr(video_posting, "resolve_saved_video_path", lambda link: tmp_path / link)
    monkeypatch.setattr(video_saves, "poster_link", lambda saved_id, file_link, duration: f"/poster/{saved_id}")
    removed_files: list[str] = []
    monkeypatch.setattr(video_saves, "remove_files", removed_files.append)
    monkeypatch.setattr(video_posting, "_launch", lambda work: work())  # the background upload runs at once
    with get_session() as s:
        s.add_all([Industry(id=1, name="IT"), Platform(id=1, name="LinkedIn", is_enabled=True, tone_rules={})])
        s.add_all([User(id=uid, email=f"{NAMES[uid].lower()}@example.com", name=NAMES[uid], role=role)
                   for uid, role in ROLES.items()])
        s.add(Video(id=5, industry_id=1, video_id="AAAAAAAAAAA", url="https://www.youtube.com/watch?v=AAAAAAAAAAA",
                    title=TITLE, description="Send purchase orders to suppliers.", duration_seconds=74,
                    channel="Microsoft Dynamics 365"))
        s.flush()
        s.add(SavedVideo(id=30, video_id=5, status="ready", file_link="v30.mp4", file_size=len(MP4), resolution=1080,
                         saved_by_id=JOY))
        s.flush()
        s.add(VideoReview(saved_video_id=30, stage="director", status="approved", caption=CAPTION,
                          requested_by_id=JOY, reviewed_by_id=DEV, reviewed_at=datetime.now(timezone.utc)))
    get_session.removed_files = removed_files
    return get_session


def _upload_instructions(url, kwargs):
    if "action=initializeUpload" in url:
        return FakeResponse(200, {"value": {
            "video": VIDEO_URN,
            "uploadToken": "",
            "uploadUrlsExpireAt": 1767225600000,
            "uploadInstructions": [
                {"uploadUrl": f"https://www.linkedin.com{PARTS[1]}?ca=vector&sig=2", "firstByte": SPLIT,
                 "lastByte": len(MP4) - 1},
                {"uploadUrl": f"https://www.linkedin.com{PARTS[0]}?ca=vector&sig=1", "firstByte": 0,
                 "lastByte": SPLIT - 1},
            ],
        }})
    if "action=finalizeUpload" in url:
        return FakeResponse(200, {})
    raise AssertionError(f"unexpected videos call {url}")


@pytest.fixture
def fake(monkeypatch):
    """LinkedIn with a ready token for Caren's personal profile; every step succeeds unless a test changes it."""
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
    fake.on("POST", "/rest/videos", _upload_instructions)
    fake.on("PUT", PARTS[0], FakeResponse(200, headers={"ETag": "etag-part-0"}))
    fake.on("PUT", PARTS[1], FakeResponse(200, headers={"ETag": "etag-part-1"}))
    fake.on("GET", VIDEO_PATH, FakeResponse(200, {"id": VIDEO_URN, "status": "AVAILABLE"}))
    fake.on("POST", "/rest/posts", FakeResponse(201, headers={"x-restli-id": POST_URN}))
    fake.on("DELETE", POST_PATH, FakeResponse(204))
    linkedin.clear_cache()
    yield fake
    linkedin.clear_cache()


@pytest.fixture
def api(db, fake):
    """`api(user_id)`: a client signed in as that person."""
    app = FastAPI()
    app.include_router(videos_router.router)
    client = TestClient(app)

    def as_user(user_id: int) -> TestClient:
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            user_id, f"{NAMES[user_id].lower()}@example.com", NAMES[user_id], ROLES[user_id])
        return client

    return as_user


def sequence(*answers):
    """A fake answer that gives these in turn, then keeps giving the last one."""
    remaining = list(answers)

    def answer(url, kwargs):
        current = remaining.pop(0) if len(remaining) > 1 else remaining[0]
        if isinstance(current, Exception):
            raise current
        return current(url, kwargs) if callable(current) else current

    return answer


def publish(api, user_id=SAM, **body):
    return api(user_id).post("/videos/saved/30/publish", json=body)


def saved_row(db) -> tuple:
    with db() as s:
        v = s.get(SavedVideo, 30)
        return v.posted_by_id, v.post_url, v.platform_post_id


def attempts(db) -> list[tuple]:
    with db() as s:
        return [(a.state, a.step, a.response_code, a.error_type, a.platform_post_id, a.video_urn, a.attempted_by_id)
                for a in s.query(VideoPostAttempt).order_by(VideoPostAttempt.id)]


def notes(db, user_id) -> list[tuple]:
    with db() as s:
        return [(n.type, n.message, n.link) for n in s.query(Notification).filter_by(user_id=user_id).order_by(
            Notification.id)]


def audits(db, action) -> list[dict]:
    with db() as s:
        return [a.details for a in s.query(AuditLog).filter_by(action=action).order_by(AuditLog.id)]


def linkedin_paths(fake) -> list[str]:
    return [p for p in fake.paths() if p not in ("/oauth/v2/introspectToken", "/v2/me")]


def video_calls(fake) -> list[str]:
    """The video steps in order, with the query action of the two POST /rest/videos calls."""
    out = []
    for method, url, _ in fake.calls:
        if method == "SLEEP":
            out.append(f"SLEEP {url}")
            continue
        path = url.split("linkedin.com", 1)[1].split("?")[0]
        if path in ("/oauth/v2/introspectToken", "/v2/me"):
            continue
        action = url.split("action=", 1)[1] if "action=" in url else ""
        out.append(f"{method} {path}{' ' + action if action else ''}")
    return out


# ---------------------------------------------------------------------------------------------
# Posting
# ---------------------------------------------------------------------------------------------
def test_a_user_posts_an_approved_video_and_the_people_around_it_hear(api, db, fake):
    resp = publish(api, SAM)
    assert resp.status_code == 200
    body = resp.json()
    assert body["attempt"]["state"] == "Posted"
    assert body["video"]["saved"]["review_stage"] == "posted"
    assert body["video"]["saved"]["post_url"] == f"https://www.linkedin.com/feed/update/{POST_URN}/"
    assert body["video"]["saved"]["removable_on_linkedin"] is True

    assert video_calls(fake) == [
        "POST /rest/videos initializeUpload",
        f"PUT {PARTS[0]}",
        f"PUT {PARTS[1]}",
        "POST /rest/videos finalizeUpload",
        f"GET {VIDEO_PATH}",
        "POST /rest/posts",
    ]
    init = next(kw["json"] for m, url, kw in fake.calls if "initializeUpload" in url)
    assert init == {"initializeUploadRequest": {"owner": "urn:li:person:782bbtaQ", "fileSizeBytes": len(MP4),
                                                "uploadCaptions": False, "uploadThumbnail": False}}
    puts = [kw for m, url, kw in fake.calls if m == "PUT"]
    assert [p["data"] for p in puts] == [MP4[:SPLIT], MP4[SPLIT:]]  # each part's own bytes, in byte order
    assert all(p["headers"] == {"Content-Type": "application/octet-stream"} for p in puts)  # no token to upload URLs
    finalize = next(kw["json"] for m, url, kw in fake.calls if "finalizeUpload" in url)
    assert finalize == {"finalizeUploadRequest": {"video": VIDEO_URN, "uploadToken": "",
                                                  "uploadedPartIds": ["etag-part-0", "etag-part-1"]}}
    post = next(kw["json"] for m, url, kw in fake.calls if url.endswith("/rest/posts"))
    assert post["author"] == "urn:li:person:782bbtaQ"
    assert post["content"] == {"media": {"id": VIDEO_URN, "title": TITLE}}
    assert post["commentary"] == ("Supplier confirmations in one workspace \\(Preview\\).\n\n"
                                  "{hashtag|\\#|Dynamics365} {hashtag|\\#|SupplyChain}")

    assert saved_row(db) == (SAM, f"https://www.linkedin.com/feed/update/{POST_URN}/", POST_URN)
    assert attempts(db) == [("Posted", None, 201, None, POST_URN, VIDEO_URN, SAM)]
    assert notes(db, SAM) == [("post_posted", f'The video "{TITLE}" is on LinkedIn now.', "/saved-videos?open=30")]
    assert notes(db, JOY) == [("post_posted", f'Sam posted the video "{TITLE}" on LinkedIn.', "/saved-videos?open=30")]
    [details] = audits(db, "publish_video")
    assert (details["title"], details["saved_video_id"], details["platform_post_id"], details["scheduled"]) == (
        TITLE, 30, POST_URN, False)
    assert activity.describe("publish_video", details) == "Published the video on LinkedIn"
    assert TOKEN not in str(audits(db, "publish_video"))


def test_how_long_each_step_took_is_kept_and_written_to_the_terminal(api, db, fake, caplog):
    caplog.set_level(logging.INFO, logger="app.linkedin_video_posting")
    caplog.set_level(logging.INFO, logger="app.linkedin")
    publish(api)
    [details] = audits(db, "publish_video")
    timings = details["timings"]
    assert set(timings) == {"upload", "processing", "post", "total"}
    assert all(isinstance(v, float) and v >= 0 for v in timings.values())
    assert timings["total"] >= max(timings["upload"], timings["processing"], timings["post"])
    assert activity._extra("publish_video", details)[0].startswith("Took ")

    lines = [r.getMessage() for r in caplog.records]
    assert lines[0] == "Saved video 30: posting it on LinkedIn. Step: upload"
    assert "Video upload: 0.1 MB in 2 part(s)" in lines
    assert any(line.startswith("Video upload: part 2 of 2 sent in ") for line in lines)
    assert "Video processing: LinkedIn says AVAILABLE" in lines
    assert any(line.startswith("Saved video 30: upload took ") and line.endswith("Step: LinkedIn processing")
               for line in lines)
    assert any(line.startswith("Saved video 30: posted on LinkedIn after ") for line in lines)
    assert not any(TOKEN in line or "sig=" in line for line in lines)  # no token or signed link in the terminal


def test_a_failed_try_keeps_the_time_it_took_too(api, db, fake):
    fake.on("POST", "/rest/videos", requests.ConnectionError("reset"))
    publish(api)
    [details] = audits(db, "publish_video_failed")
    assert set(details["timings"]) == {"upload", "total"}


def test_check_back_shows_how_the_try_went_and_the_lists_show_it(api, fake):
    before = api(SAM).get("/videos/saved/30/publish").json()
    assert before["attempt"] is None and before["video"]["saved"]["publish_attempt"] is None
    publish(api)
    after = api(JOY).get("/videos/saved/30/publish").json()
    assert after["attempt"]["state"] == "Posted"
    [listed] = api(JOY).get("/videos/saved").json()["items"]
    assert listed["saved"]["publish_attempt"]["state"] == "Posted"
    assert api(JOY).get("/videos/saved/99/publish").status_code == 404


def test_the_steps_are_recorded_while_it_runs(api, db, fake):
    seen = []

    def step_now():
        with db() as s:
            a = s.query(VideoPostAttempt).one()
            seen.append((a.state, a.step, a.video_urn))

    fake.on("GET", VIDEO_PATH, lambda url, kw: (step_now(), FakeResponse(200, {"status": "AVAILABLE"}))[1])
    fake.on("POST", "/rest/posts", lambda url, kw: (step_now(), FakeResponse(201, headers={"x-restli-id": POST_URN}))[1])
    publish(api)
    assert seen == [("Sending", "processing", None), ("Sending", "post", VIDEO_URN)]


def test_it_waits_while_linkedin_processes_the_video(api, db, fake):
    fake.on("GET", VIDEO_PATH, sequence(FakeResponse(200, {"status": "PROCESSING"}),
                                        FakeResponse(200, {"status": "PROCESSING"}),
                                        FakeResponse(200, {"status": "AVAILABLE"})))
    assert publish(api).json()["attempt"]["state"] == "Posted"
    calls = video_calls(fake)
    assert calls[calls.index(f"GET {VIDEO_PATH}"):] == [f"GET {VIDEO_PATH}", "SLEEP 5", f"GET {VIDEO_PATH}", "SLEEP 5",
                                                         f"GET {VIDEO_PATH}", "POST /rest/posts"]


def test_processing_that_takes_too_long_is_a_refusal(api, db, fake, monkeypatch):
    ticks = iter(range(0, 10_000, 100))
    monkeypatch.setattr(linkedin, "_clock", lambda: next(ticks))
    fake.on("GET", VIDEO_PATH, FakeResponse(200, {"status": "PROCESSING"}))
    body = publish(api).json()
    assert body["attempt"]["state"] == "Rejected"
    assert body["attempt"]["message"] == "LinkedIn was still processing the video after 10 minutes. Please try again."
    assert "POST /rest/posts" not in video_calls(fake)


def test_processing_failed_is_a_refusal_nothing_is_posted_and_it_can_be_tried_again(api, db, fake):
    fake.on("GET", VIDEO_PATH, FakeResponse(200, {"status": "PROCESSING_FAILED",
                                                  "processingFailureReason": "Unsupported codec"}))
    body = publish(api).json()
    assert body["attempt"] == {**body["attempt"], "state": "Rejected", "step": "upload",
                               "message": "LinkedIn could not process the video (Unsupported codec)."}
    assert body["video"]["saved"]["review_stage"] == "ready_to_post"
    assert "POST /rest/posts" not in video_calls(fake)
    assert saved_row(db) == (None, None, None)
    assert notes(db, SAM) == [("post_failed", f'LinkedIn didn\'t post the video "{TITLE}". LinkedIn could not '
                                              "process the video (Unsupported codec).", "/saved-videos?open=30")]
    assert notes(db, JOY) == []
    [details] = audits(db, "publish_video_failed")
    assert (details["code"], details["step"], details["title"]) == ("PROCESSING_FAILED", "upload", TITLE)

    fake.on("GET", VIDEO_PATH, FakeResponse(200, {"status": "AVAILABLE"}))
    assert publish(api).json()["attempt"]["state"] == "Posted"  # a refusal can be tried again at once


def test_when_the_token_may_not_read_the_video_it_waits_and_retries_while_linkedin_says_not_ready(api, db, fake):
    fake.on("GET", VIDEO_PATH, FakeResponse(403, {"message": "Not enough permissions"}))
    fake.on("POST", "/rest/posts", sequence(
        FakeResponse(400, {"message": "Video urn:li:video:C5F10AQ is still processing"}),
        FakeResponse(201, headers={"x-restli-id": POST_URN})))
    assert publish(api).json()["attempt"]["state"] == "Posted"
    calls = video_calls(fake)
    assert calls[calls.index(f"GET {VIDEO_PATH}"):] == [f"GET {VIDEO_PATH}", "SLEEP 30", "POST /rest/posts",
                                                         "SLEEP 15", "POST /rest/posts"]


def test_other_refusals_of_the_post_are_not_retried(api, db, fake):
    fake.on("POST", "/rest/posts", FakeResponse(403, {"message": "Not enough permissions to create a post"}))
    body = publish(api).json()
    assert body["attempt"]["state"] == "Rejected" and body["attempt"]["step"] == "post"
    assert video_calls(fake).count("POST /rest/posts") == 1


def test_a_part_that_did_not_arrive_is_sent_once_more(api, db, fake):
    fake.on("PUT", PARTS[1], sequence(requests.ConnectionError("reset"),
                                      FakeResponse(200, headers={"ETag": "etag-part-1"})))
    assert publish(api).json()["attempt"]["state"] == "Posted"
    assert video_calls(fake).count(f"PUT {PARTS[1]}") == 2


def test_an_upload_that_keeps_failing_is_a_refusal(api, db, fake):
    fake.on("PUT", PARTS[0], requests.ConnectionError("reset"))
    body = publish(api).json()
    assert body["attempt"]["state"] == "Rejected"
    assert body["attempt"]["message"] == "The video upload to LinkedIn stopped part-way. Please try again."
    calls = video_calls(fake)
    assert calls.count(f"PUT {PARTS[0]}") == 3 and "SLEEP 2" in calls and "SLEEP 5" in calls
    assert "POST /rest/videos finalizeUpload" not in calls


# A dropped connection (22 Dec: "LinkedIn could not be reached" while starting the upload) is tried again on every
# call that is safe to repeat.
DROP = requests.ConnectionError("Connection reset by peer")


def _videos_dropping(action: str, *answers):
    """POST /rest/videos where `action` (initializeUpload / finalizeUpload) gives these answers in turn, then the
    usual one."""
    remaining = list(answers)

    def answer(url, kwargs):
        if action in url and remaining:
            current = remaining.pop(0)
            if isinstance(current, Exception):
                raise current
            return current
        return _upload_instructions(url, kwargs)

    return answer


@pytest.mark.parametrize("which", ["initializeUpload", "finalizeUpload", "status"])
def test_a_dropped_connection_while_uploading_is_tried_again(api, db, fake, which):
    if which == "status":
        fake.on("GET", VIDEO_PATH, sequence(DROP, FakeResponse(200, {"status": "AVAILABLE"})))
        step = f"GET {VIDEO_PATH}"
    else:
        fake.on("POST", "/rest/videos", _videos_dropping(which, DROP))
        step = f"POST /rest/videos {which}"
    body = publish(api).json()
    assert body["attempt"]["state"] == "Posted"
    calls = video_calls(fake)
    first = calls.index(step)
    assert calls[first:first + 3] == [step, "SLEEP 2", step]
    assert calls.count("POST /rest/posts") == 1


def test_a_connection_that_stays_down_is_a_refusal_after_three_tries(api, db, fake):
    fake.on("POST", "/rest/videos", _videos_dropping("initializeUpload", DROP, DROP, DROP))
    body = publish(api).json()
    assert body["attempt"]["state"] == "Rejected" and body["attempt"]["step"] == "upload"
    assert body["attempt"]["message"] == "LinkedIn could not be reached. Please try again."
    assert video_calls(fake) == ["POST /rest/videos initializeUpload", "SLEEP 2", "POST /rest/videos initializeUpload",
                                 "SLEEP 5", "POST /rest/videos initializeUpload"]


def test_a_finish_that_got_through_before_the_connection_dropped_carries_on(api, db, fake):
    fake.on("POST", "/rest/videos", _videos_dropping(
        "finalizeUpload", DROP, FakeResponse(400, {"message": "Upload has already been finalized"})))
    fake.on("GET", VIDEO_PATH, sequence(FakeResponse(200, {"status": "PROCESSING"}),
                                        FakeResponse(200, {"status": "AVAILABLE"})))
    assert publish(api).json()["attempt"]["state"] == "Posted"


def test_a_finish_refused_after_a_dropped_connection_is_a_refusal_when_the_video_isnt_finished(api, db, fake):
    fake.on("POST", "/rest/videos", _videos_dropping(
        "finalizeUpload", DROP, FakeResponse(400, {"message": "Invalid upload token"})))
    fake.on("GET", VIDEO_PATH, FakeResponse(200, {"status": "WAITING_UPLOAD"}))
    body = publish(api).json()
    assert body["attempt"]["state"] == "Rejected"
    assert body["attempt"]["message"] == "LinkedIn did not finish the video upload: Invalid upload token"
    assert "POST /rest/posts" not in video_calls(fake)


def test_a_post_whose_connection_never_opened_is_tried_again(api, db, fake):
    fake.on("POST", "/rest/posts", sequence(requests.ConnectTimeout("connect timed out"),
                                            FakeResponse(201, headers={"x-restli-id": POST_URN})))
    assert publish(api).json()["attempt"]["state"] == "Posted"
    calls = video_calls(fake)
    assert calls[calls.index("POST /rest/posts"):] == ["POST /rest/posts", "SLEEP 15", "POST /rest/posts"]


def test_an_unanswered_post_is_unknown_and_needs_a_look_before_trying_again(api, db, fake):
    fake.on("POST", "/rest/posts", requests.ReadTimeout("no answer"))
    body = publish(api).json()
    assert body["attempt"]["state"] == "Unknown"
    assert video_calls(fake).count("POST /rest/posts") == 1  # an unanswered create is never repeated
    assert body["video"]["saved"]["review_stage"] == "ready_to_post"
    assert notes(db, SAM)[-1][0] == "post_failed" and "didn't confirm" in notes(db, SAM)[-1][1]
    [details] = audits(db, "publish_video_unknown")
    assert details["step"] == "post"

    again = publish(api)
    assert again.status_code == 409 and "may have posted it" in again.json()["detail"]
    fake.on("POST", "/rest/posts", FakeResponse(201, headers={"x-restli-id": POST_URN}))
    assert publish(api, confirm_not_posted=True).json()["attempt"]["state"] == "Posted"


def test_a_duplicate_answer_means_an_earlier_try_posted_it(api, db, fake):
    fake.on("POST", "/rest/posts", FakeResponse(422, {"message": f"Content is a duplicate of {POST_URN}"}))
    body = publish(api).json()
    assert body["attempt"]["state"] == "Posted"
    assert saved_row(db) == (SAM, f"https://www.linkedin.com/feed/update/{POST_URN}/", POST_URN)
    assert audits(db, "publish_video")[0]["already_on_linkedin"] is True


def test_a_second_press_while_it_is_being_posted_is_refused(api, db, fake):
    with db() as s:
        s.add(VideoPostAttempt(saved_video_id=30, state="Sending", step="processing", attempted_by_id=JOY,
                               attempted_at=datetime.now(timezone.utc) - timedelta(minutes=12)))
    resp = publish(api)
    assert resp.status_code == 409 and "being posted on LinkedIn right now" in resp.json()["detail"]
    assert api(JOY).post("/videos/saved/30/mark-posted", json={}).status_code == 409
    assert linkedin_paths(fake) == []


def test_a_try_left_sending_too_long_counts_as_unknown(api, db, fake):
    with db() as s:
        s.add(VideoPostAttempt(saved_video_id=30, state="Sending", step="upload", attempted_by_id=JOY,
                               attempted_at=datetime.now(timezone.utc) - timedelta(minutes=25)))
    assert api(SAM).get("/videos/saved/30/publish").json()["attempt"]["state"] == "Unknown"
    assert publish(api).status_code == 409
    assert publish(api, confirm_not_posted=True).json()["attempt"]["state"] == "Posted"


@pytest.mark.parametrize("change, detail", [
    ("in_review", "once the Director approves its caption"),
    ("posted", "already posted"),
    ("saving", "Save the video before posting it"),
    ("missing_file", "file is missing"),
    ("small_file", "too small for LinkedIn"),
    ("too_long", "from 3 seconds to 30 minutes"),
])
def test_publish_is_refused_when_the_video_cant_be_posted(api, db, fake, tmp_path, change, detail):
    with db() as s:
        saved = s.get(SavedVideo, 30)
        if change == "in_review":
            s.add(VideoReview(saved_video_id=30, stage="marketing", status="pending", caption=CAPTION,
                              requested_by_id=JOY))
        elif change == "posted":
            saved.posted_at = datetime.now(timezone.utc)
        elif change == "saving":
            saved.status = "saving"
        elif change == "missing_file":
            (tmp_path / "v30.mp4").unlink()
        elif change == "small_file":
            (tmp_path / "v30.mp4").write_bytes(b"tiny")
        elif change == "too_long":
            s.get(Video, 5).duration_seconds = 31 * 60
    resp = publish(api)
    assert resp.status_code == 409 and detail in resp.json()["detail"]
    assert linkedin_paths(fake) == [] and attempts(db) == []


def test_publish_is_refused_while_linkedin_is_not_set_up(api, db, fake, monkeypatch):
    monkeypatch.delenv("LINKEDIN_ACCESS_TOKEN")
    resp = publish(api)
    assert resp.status_code == 409 and "LINKEDIN_ACCESS_TOKEN" in resp.json()["detail"]
    assert fake.calls == [] and attempts(db) == []


def test_publish_of_a_saved_video_that_doesnt_exist_is_404(api):
    assert api(SAM).post("/videos/saved/99/publish", json={}).status_code == 404


# ---------------------------------------------------------------------------------------------
# A scheduled video posts itself
# ---------------------------------------------------------------------------------------------
def _schedule(db, by=SAM, minutes_ago=1) -> datetime:
    now = datetime.now(timezone.utc)
    with db() as s:
        saved = s.get(SavedVideo, 30)
        saved.scheduled_for = now - timedelta(minutes=minutes_ago)
        saved.scheduled_by_id = by
    return now


@pytest.mark.parametrize("by", [JOY, SAM, MIRA])
def test_a_scheduled_video_posts_itself_at_its_time_whoever_scheduled_it(api, db, fake, by):
    _schedule(db, by)
    listed = api(JOY).get("/videos/saved").json()["items"][0]["saved"]
    assert listed["review_stage"] == "scheduled" and listed["auto_publish"] is True
    assert scheduler.notify_due_videos(now=datetime.now(timezone.utc)) == 1
    assert saved_row(db) == (by, f"https://www.linkedin.com/feed/update/{POST_URN}/", POST_URN)
    posted = ("post_posted", f'The video "{TITLE}" was posted on LinkedIn at its scheduled time.',
              "/saved-videos?open=30")
    for user_id in dict.fromkeys((by, JOY)):
        assert notes(db, user_id) == [posted]
    assert audits(db, "publish_video")[0]["scheduled"] is True
    assert scheduler.notify_due_videos(now=datetime.now(timezone.utc)) == 0  # once


def test_a_scheduled_video_linkedin_refuses_brings_the_reminder_with_the_reason(api, db, fake):
    _schedule(db, SAM)
    fake.on("GET", VIDEO_PATH, FakeResponse(200, {"status": "PROCESSING_FAILED"}))
    assert scheduler.notify_due_videos(now=datetime.now(timezone.utc)) == 1
    for user_id in (SAM, JOY):
        [(kind, message, link)] = notes(db, user_id)
        assert kind == "post_due" and link == "/saved-videos?open=30"
        assert message.startswith(f'The video "{TITLE}" is due on LinkedIn. It was scheduled for ')
        assert message.endswith("The app couldn't post it by itself. LinkedIn could not process the video.")


@pytest.mark.parametrize("case, reason", [
    ("late", "The app was off at the scheduled time, so it didn't post it by itself."),
    ("expired", "The app couldn't post it by itself. The LinkedIn token has expired."),
    ("not_set_up", None),
])
def test_when_it_cant_post_by_itself_the_reminder_says_why(api, db, fake, monkeypatch, case, reason):
    _schedule(db, SAM, minutes_ago=30 if case == "late" else 1)
    if case == "expired":
        fake.on("POST", "/oauth/v2/introspectToken", introspection(-1, active=False, status="expired"))
    if case == "not_set_up":
        monkeypatch.delenv("LINKEDIN_ACCESS_TOKEN")
    assert scheduler.notify_due_videos(now=datetime.now(timezone.utc)) == 1
    [(kind, message, _link)] = notes(db, SAM)
    assert kind == "post_due" and "/rest/videos" not in fake.paths()
    if reason:
        assert reason in message
    else:
        assert message.endswith("IST.")  # only the reminder
    assert saved_row(db) == (None, None, None)


# ---------------------------------------------------------------------------------------------
# Remove from LinkedIn
# ---------------------------------------------------------------------------------------------
def remove(api, user_id, **body):
    return api(user_id).post("/videos/saved/30/remove-from-linkedin", json=body)


@pytest.mark.parametrize("remover", [MIRA, DEV, ADA])
def test_the_three_roles_remove_a_posted_video_and_it_is_ready_to_post_again(api, db, fake, remover):
    with db() as s:
        s.get(SavedVideo, 30).scheduled_by_id = SAM
        s.get(SavedVideo, 30).scheduled_for = datetime.now(timezone.utc) + timedelta(days=1)
    publish(api, SAM)
    resp = remove(api, remover)
    assert resp.status_code == 200
    assert (resp.json()["state"], resp.json()["video"]["saved"]["review_stage"]) == ("removed", "ready_to_post")
    assert ("DELETE", POST_PATH) in [(m, url.split("linkedin.com", 1)[1]) for m, url, _ in fake.calls]
    delete_headers = next(kw["headers"] for m, url, kw in fake.calls if m == "DELETE")
    assert delete_headers["X-RestLi-Method"] == "DELETE"
    with db() as s:
        v = s.get(SavedVideo, 30)
        assert (v.posted_at, v.post_url, v.platform_post_id, v.scheduled_for, v.scheduled_by_id) == (None,) * 5
    removed = notes(db, JOY)[-1]
    assert removed == ("post_removed", f'{NAMES[remover]} removed the video "{TITLE}" from LinkedIn. It\'s back in '
                                       "Ready to post.", "/saved-videos?open=30")
    assert notes(db, SAM)[-1] == removed  # who posted it
    assert all(n[0] != "post_removed" for n in notes(db, remover))
    [details] = audits(db, "remove_video_from_linkedin")
    assert (details["deleted_urn"], details["removed_on_linkedin"], details["title"]) == (POST_URN, True, TITLE)

    assert publish(api, SAM).json()["attempt"]["state"] == "Posted"  # it can be posted again


def test_a_user_cant_remove_a_video_from_linkedin(api, db, fake):
    publish(api, SAM)
    assert remove(api, SAM).status_code == 403
    assert saved_row(db)[2] == POST_URN


def test_nothing_to_remove_when_it_isnt_posted(api, fake):
    resp = remove(api, MIRA)
    assert resp.status_code == 409 and "isn't marked as posted" in resp.json()["detail"]


def test_linkedin_refusing_the_delete_changes_nothing(api, db, fake):
    publish(api, SAM)
    fake.on("DELETE", POST_PATH, FakeResponse(403, {"message": "Not enough permissions"}))
    resp = remove(api, MIRA)
    assert resp.status_code == 502 and "didn't let the app delete it" in resp.json()["detail"]
    assert saved_row(db)[2] == POST_URN
    assert audits(db, "remove_video_from_linkedin") == []


def test_a_dropped_connection_while_removing_is_tried_again(api, db, fake):
    publish(api, SAM)
    fake.on("DELETE", POST_PATH, sequence(DROP, FakeResponse(204)))
    resp = remove(api, MIRA)
    assert resp.status_code == 200 and resp.json()["state"] == "removed"
    assert [m for m, _, _ in fake.calls].count("DELETE") == 2


def test_a_video_posted_by_hand_moves_back_only_when_asked(api, db, fake):
    assert api(JOY).post("/videos/saved/30/mark-posted", json={
        "post_url": "https://www.linkedin.com/posts/caren-francis_dynamics365-activity-7300-abc"}).status_code == 200
    resp = remove(api, DEV)
    assert resp.status_code == 409 and "posted by hand" in resp.json()["detail"]
    moved = remove(api, DEV, app_only=True)
    assert moved.json()["state"] == "moved_back"
    assert moved.json()["video"]["saved"]["review_stage"] == "ready_to_post"
    assert "DELETE" not in [m for m, _, _ in fake.calls]
    assert notes(db, JOY)[-1][1].endswith("It was posted by hand, so it has to be deleted on LinkedIn by hand.")


def test_a_pasted_share_link_is_deleted_on_linkedin(api, db, fake):
    api(JOY).post("/videos/saved/30/mark-posted",
                  json={"post_url": f"https://www.linkedin.com/feed/update/{POST_URN}/"})
    assert api(JOY).get("/videos/saved").json()["items"][0]["saved"]["removable_on_linkedin"] is True
    assert remove(api, ADA).json()["state"] == "removed"


def test_a_copy_of_a_removed_video_is_not_marked_posted(api, db, fake):
    publish(api, SAM)
    remove(api, MIRA)
    fake.on("POST", "/rest/posts", FakeResponse(422, {"message": f"Content is a duplicate of {POST_URN}"}))
    body = publish(api, SAM).json()
    assert body["attempt"]["state"] == "Rejected"
    assert body["attempt"]["message"] == video_posting.COPY_OF_REMOVED
    assert saved_row(db) == (None, None, None)


# ---------------------------------------------------------------------------------------------
# Deleting a saved video
# ---------------------------------------------------------------------------------------------
def test_anyone_deletes_a_saved_video_that_isnt_on_linkedin_with_its_tries(api, db, fake):
    fake.on("GET", VIDEO_PATH, FakeResponse(200, {"status": "PROCESSING_FAILED"}))
    publish(api, SAM)
    assert api(SAM).delete("/videos/saved/30").status_code == 204
    with db() as s:
        assert s.query(SavedVideo).count() == 0 and s.query(VideoPostAttempt).count() == 0
    assert db.removed_files == ["v30.mp4"]
    [details] = audits(db, "delete_saved_video")
    assert (details["title"], details["was_posted"], details["deleted_on_linkedin"]) == (TITLE, False, None)


def test_a_user_cant_delete_a_video_that_is_on_linkedin(api, db, fake):
    publish(api, SAM)
    resp = api(SAM).delete("/videos/saved/30")
    assert resp.status_code == 403 and resp.json()["detail"] == videos_router.ON_LINKEDIN_ROLES
    bulk = api(SAM).post("/videos/saved/delete", json={"ids": [30]}).json()
    assert bulk == {"deleted": [], "freed_bytes": 0, "skipped": [{"id": 30, "reason": videos_router.ON_LINKEDIN_ROLES}]}
    assert saved_row(db)[2] == POST_URN and "DELETE" not in [m for m, _, _ in fake.calls]


@pytest.mark.parametrize("deleter", [MIRA, DEV, ADA])
def test_the_three_roles_delete_it_on_linkedin_first(api, db, fake, deleter):
    publish(api, SAM)
    bulk = api(deleter).post("/videos/saved/delete", json={"ids": [30]}).json()
    assert (bulk["deleted"], bulk["skipped"]) == ([30], [])
    assert [m for m, _, _ in fake.calls].count("DELETE") == 1
    [details] = audits(db, "delete_saved_video")
    assert (details["was_posted"], details["deleted_on_linkedin"]) == (True, POST_URN)
    assert activity.describe("delete_saved_video", details) == "Deleted the saved video, on LinkedIn too"


def test_when_linkedin_refuses_the_delete_the_video_is_kept(api, db, fake):
    publish(api, SAM)
    fake.on("DELETE", POST_PATH, FakeResponse(500, {"message": "Internal error"}))
    resp = api(MIRA).delete("/videos/saved/30")
    assert resp.status_code == 502 and "LinkedIn didn't delete it there" in resp.json()["detail"]
    with db() as s:
        assert s.get(SavedVideo, 30) is not None
    assert db.removed_files == []


def test_a_video_posted_by_hand_is_deleted_in_the_app_only(api, db, fake):
    api(JOY).post("/videos/saved/30/mark-posted", json={})
    assert api(ADA).delete("/videos/saved/30").status_code == 204
    assert "DELETE" not in [m for m, _, _ in fake.calls]
    [details] = audits(db, "delete_saved_video")
    assert (details["was_posted"], details["deleted_on_linkedin"]) == (True, None)


def test_a_video_being_posted_isnt_deleted(api, db, fake):
    with db() as s:
        s.add(VideoPostAttempt(saved_video_id=30, state="Sending", step="upload", attempted_by_id=JOY,
                               attempted_at=datetime.now(timezone.utc)))
    resp = api(ADA).delete("/videos/saved/30")
    assert resp.status_code == 409 and resp.json()["detail"] == videos_router.BEING_POSTED
