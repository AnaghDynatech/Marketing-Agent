"""SQLAlchemy models for the 16 tables in the architecture doc's data model.

Only a subset is actively used by the Research Agent today (Industry, Source,
SourceItem, ResearchRun, Topic, Job, AuditLog). The rest (User, Platform,
Post*, Asset, Notification) are defined now as the schema foundation so later
agents (Content, Visual, Edit, Packager, Publisher) can be wired in without a
schema migration fire-drill, per the architecture's own build order ("Build
the main path first... PostgreSQL tables... foundation").
"""
from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    # "user" (default) requests a version be chosen; "marketing_head"/"admin"
    # approve or reject those requests (see ApprovalRequest below) and can
    # revoke an already-approved version. "admin" additionally manages roles
    # from the Security Roles page. Enforced in app.auth.require_roles.
    role: Mapped[str] = mapped_column(String(50), default="user")
    # Nullable: someone added by Microsoft (Entra ID) sign-in has no password.
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Industry(Base):
    __tablename__ = "industries"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Platform(Base):
    __tablename__ = "platforms"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    tone_rules: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class PlatformAccount(Base):
    __tablename__ = "platform_accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    platform_id: Mapped[int] = mapped_column(ForeignKey("platforms.id"))
    account_name: Mapped[str] = mapped_column(String(200))
    # Pointer to the secret name in Key Vault - never the token itself.
    secret_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    connected_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    connected_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Source(Base):
    """One link the Research Agent reads: a blog, an eBook page or a video, with a category. Files uploaded
    to add sources in bulk are read and discarded, so no file name, path or note is kept here."""

    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_type: Mapped[str] = mapped_column(String(20))  # blog | ebook | video
    category: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(String(1000))
    industry_id: Mapped[int] = mapped_column(ForeignKey("industries.id"))
    auto_fetchable: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("industry_id", "url", name="uq_source_industry_url"),)


class SourceItem(Base):
    """A fetch log: every item we've pulled from a source, so repeats are tracked."""

    __tablename__ = "source_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    url: Mapped[str] = mapped_column(String(1000), unique=True, index=True)
    title: Mapped[str] = mapped_column(Text)
    published_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class VideoTranscript(Base):
    """Permanent cache of a YouTube video's subtitle track, keyed by video URL,
    so the same video is never re-fetched. `has_transcript=False` is written
    only when YouTube confirms there's no caption track at all; a fetch that
    merely failed this run (timeout, blocked, etc.) writes no row, so it's
    retried next time instead of being wrongly recorded as permanent."""

    __tablename__ = "video_transcripts"

    id: Mapped[int] = mapped_column(primary_key=True)
    video_url: Mapped[str] = mapped_column(String(500), unique=True, index=True)
    video_id: Mapped[str] = mapped_column(String(20))
    has_transcript: Mapped[bool] = mapped_column(Boolean)
    transcript_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    transcript_language: Mapped[str | None] = mapped_column(String(20), nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Video(Base):
    """A regular YouTube video (never a Short) kept by the Video Agent: 3 minutes or shorter, inside Dynatech's scope
    and one in which Microsoft itself presents its product, service or an update of it, never a customer story
    (Marketing team: YouTube is used only for video posts, never for topics). Keeps what the Video Agent page
    shows (title, YouTube's own description, duration, channel name as YouTube shows it) plus the link, YouTube id and
    upload date.
    The scope judge reads only the title and the YouTube description. Who ran the agent and why each video was kept or
    left out is in audit_log (action "video_checked"). See video_agent/agent.py."""

    __tablename__ = "videos"

    id: Mapped[int] = mapped_column(primary_key=True)
    industry_id: Mapped[int] = mapped_column(ForeignKey("industries.id"))
    video_id: Mapped[str] = mapped_column(String(20))  # YouTube's 11-character id
    url: Mapped[str] = mapped_column(String(500))
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)  # YouTube's own description
    duration_seconds: Mapped[int] = mapped_column(Integer)
    # The YouTube source's name (its category on the Sources page). Plain text, so deleting a source never touches
    # the videos already kept.
    channel: Mapped[str] = mapped_column(String(200))
    published_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # upload date

    __table_args__ = (UniqueConstraint("industry_id", "video_id", name="uq_video_industry_video_id"),)


class SavedVideo(Base):
    """A kept video downloaded from YouTube in its highest resolution (Save on the Video Agent page, app/video_saves.py)
    so it can be previewed in the app and posted on LinkedIn. The MP4 is in the app's file storage (app/storage.py
    SAVED_VIDEO_ROOT); this row says where, who saved it, when it is scheduled to be posted (once the Director approved
    its caption: VideoReview) and, once it is on LinkedIn, who posted it and the link: the app posted it
    (app/linkedin_video_posting.py; each try is a VideoPostAttempt) or someone posted it by hand and confirmed it
    here."""

    __tablename__ = "saved_videos"

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), unique=True)
    # saving (downloading in the background) | ready | failed (see error; Save tries again)
    status: Mapped[str] = mapped_column(String(20), default="saving")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)  # why the last download failed, in plain words
    # Relative to SAVED_VIDEO_ROOT. While saving: the download's random name without extension.
    file_link: Mapped[str] = mapped_column(String(300))
    file_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # bytes, once saved
    # 1080 for 1080p: the shorter side, so a vertical Short (1080 x 1920) is 1080p too. Unknown for some videos.
    resolution: Mapped[int | None] = mapped_column(Integer, nullable=True)
    saved_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    saved_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    posted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    posted_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    post_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # Once the Director approved its caption, anyone can schedule it (stored in UTC, shown in IST), as for an approved
    # post: when the time arrives the app posts it on LinkedIn (app/scheduler.py), handled once (due_notified_at);
    # when it can't, whoever scheduled and saved it get a reminder to post it by hand. Added by
    # scripts/add_video_schedule_columns.py.
    scheduled_for: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scheduled_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    due_notified_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The LinkedIn post's ID (urn:li:share:...) once the app posted it, so Remove from LinkedIn can delete it there.
    # Added by scripts/add_linkedin_video_posting.py.
    platform_post_id: Mapped[str | None] = mapped_column(String(200), nullable=True)


class VideoReview(Base):
    """One review step for a saved video's LinkedIn caption, like ApprovalRequest for a post version (app/workflow.py):
    sending the video for approval files a `marketing` row; when a Marketing reviewer (Marketing Head or Admin)
    approves it, a `director` row follows with the same caption; when the Director (Director or Admin) approves that,
    the video is ready to post. A rejection keeps the reviewer's comment in `review_note` and sends the video back to
    the person who saved or sent it; sending it again starts at Marketing. Rows are kept after review as the history.
    `caption` is the post text exactly as sent, hashtags included. See app/video_reviews.py."""

    __tablename__ = "video_reviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    saved_video_id: Mapped[int] = mapped_column(ForeignKey("saved_videos.id", ondelete="CASCADE"), index=True)
    stage: Mapped[str] = mapped_column(String(20), default="marketing")  # marketing | director
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | approved | rejected
    caption: Mapped[str] = mapped_column(Text)
    requested_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    requested_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reviewed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)  # the reviewer's comment when sent back


class ResearchRun(Base):
    __tablename__ = "research_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    industry_id: Mapped[int] = mapped_column(ForeignKey("industries.id"))
    ist_date: Mapped[dt.date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20))  # ok | partial | failed | in_progress
    candidate_count: Mapped[int] = mapped_column(Integer, default=0)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    skipped_sources: Mapped[list] = mapped_column(JSON, default=list)
    used_web_search: Mapped[bool] = mapped_column(Boolean, default=False)
    # How many topics the caller asked for (user-selectable, e.g. 5/10/15) -
    # a cache hit only reuses a prior run that asked for this same count.
    topics_per_run: Mapped[int] = mapped_column(Integer, default=10)
    triggered_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    started_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    topics: Mapped[list["Topic"]] = relationship(back_populates="research_run")

    # Append-only: a day can have several runs (manual refreshes), each kept
    # as its own row. "Today's cached topics" means the latest row for a
    # given industry/date, not the only one - see cache.load_cached_run.


class Topic(Base):
    __tablename__ = "topics"

    id: Mapped[int] = mapped_column(primary_key=True)
    research_run_id: Mapped[int | None] = mapped_column(ForeignKey("research_runs.id"), nullable=True)
    industry_id: Mapped[int] = mapped_column(ForeignKey("industries.id"))
    rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    topic_name: Mapped[str] = mapped_column(String(300))
    caption: Mapped[str] = mapped_column(Text)
    short_brief: Mapped[str] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(String(20))
    source_link: Mapped[str] = mapped_column(String(1000))
    score: Mapped[int] = mapped_column(Integer)
    is_own_topic: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    # Free-text attribution for an own-topic submitted before real sign-in
    # exists; once auth is added, created_by_id becomes the source of truth.
    author_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    research_run: Mapped[ResearchRun | None] = relationship(back_populates="topics")


class Post(Base):
    __tablename__ = "posts"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    industry_id: Mapped[int] = mapped_column(ForeignKey("industries.id"))
    topic_id: Mapped[int | None] = mapped_column(ForeignKey("topics.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="Drafting")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PostPlatform(Base):
    __tablename__ = "post_platforms"

    id: Mapped[int] = mapped_column(primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id"))
    platform_id: Mapped[int] = mapped_column(ForeignKey("platforms.id"))
    # Drafting | Awaiting approval | Marketing approval | Director approval | Ready to post | Scheduled | Posted:
    # the furthest any of its versions has got (each version has its own status, app/workflow.py version_status).
    # Decided in one place: app/workflow.py derive_status, applied by content.py _recompute_status.
    status: Mapped[str] = mapped_column(String(30), default="Drafting")
    platform_post_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Once the Director approves, anyone can schedule it (stored in UTC, shown in IST) or confirm it was posted.
    scheduled_for: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scheduled_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    posted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    posted_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    post_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    due_notified_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (UniqueConstraint("post_id", "platform_id", name="uq_post_platform"),)


class PostVersion(Base):
    __tablename__ = "post_versions"

    id: Mapped[int] = mapped_column(primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id"))
    platform_id: Mapped[int] = mapped_column(ForeignKey("platforms.id"))
    version_number: Mapped[int] = mapped_column(Integer)
    caption: Mapped[str | None] = mapped_column(Text, nullable=True)
    hashtags: Mapped[list] = mapped_column(JSON, default=list)
    # The page angle this version's text on the image was written in: the title of a content-angle note in the
    # Assistant's notebook (content_agent/page_angles.py, since 24 Dec 2026), kept as it was then. An edit keeps the
    # page, so a version made by an edit keeps its source's angle. None before then or when no angle was live.
    angle: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # Verbatim snippets the model claims support this version's facts, and
    # whichever of those the code could NOT verify against the source text -
    # never dropped or auto-fixed, just surfaced so a human reviews them.
    facts_used: Mapped[list] = mapped_column(JSON, default=list)
    unsupported_snippets: Mapped[list] = mapped_column(JSON, default=list)
    grounding_warning: Mapped[bool] = mapped_column(Boolean, default=False)
    validation_warnings: Mapped[list] = mapped_column(JSON, default=list)
    image_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    post_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_brief: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_link: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # The clean AI-painted background behind image_link, with no text/logo/
    # asset baked in - None for any version predating the layers feature, or
    # whose image_link came from the AI-brush (inpaint) tool instead, which
    # necessarily re-flattens everything. Non-null here + a non-empty
    # image_layers below is what the frontend uses to decide whether the
    # canvas's Layers tab is available for a given version.
    background_image_link: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # Ordered list of layer dicts drawn on top of background_image_link to
    # produce image_link - array order IS z-order (index 0 at the back).
    # Each: {"id", "type": "text"|"logo"|"asset", "x", "y", "width",
    # "height" (all fractions 0-1 of the image), "text", "asset_link"}. See
    # visual_agent.compositor.render_layers, the only thing that reads this.
    image_layers: Mapped[list] = mapped_column(JSON, default=list)
    # Which graphic shape this version was written for (headline_boxes,
    # carousel, one_pager, event_or_webinar - see content_agent.llm_client.
    # LAYOUTS) and the structured text for that shape (headline/boxes/
    # slides/sections/etc.) - image_text above stays as a short legacy
    # summary so older callers keep working.
    layout: Mapped[str | None] = mapped_column(String(30), nullable=True)
    graphic: Mapped[dict] = mapped_column(JSON, default=dict)
    # Facts the model had to mark "TBC" (a missing date, venue, speaker...)
    # because the source material didn't give them - never guessed.
    missing_info: Mapped[list] = mapped_column(JSON, default=list)
    # What the image should CONTAIN, informationally (eye-catcher badge
    # text, the main visual to depict, what to avoid) - read by the Image
    # Prompt agent instead of it guessing on its own. See
    # content_agent.llm_client's visual_direction docs.
    visual_direction: Mapped[dict] = mapped_column(JSON, default=dict)
    # Whether/how the source link got read to fill out this version - see
    # content_agent.llm_client.resolve_source_page.
    source_page_used: Mapped[bool] = mapped_column(Boolean, default=False)
    source_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    is_chosen: Mapped[bool] = mapped_column(Boolean, default=False)
    is_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("post_id", "platform_id", "version_number", name="uq_post_version"),
    )


class Asset(Base):
    """A brand asset the Visual Agent may draw on when building an image -
    a logo, a partner badge, an icon, a font, anything. Whatever file is
    uploaded here is stored and served byte-for-byte: no code path may ever
    send an asset's file content to an image-generating or image-editing
    model call. The only place an asset's actual pixels may end up in a
    generated image is a pure Pillow paste (see visual_agent/compositor.py),
    which cannot redraw, recolor or otherwise alter a single one of them -
    the model only ever sees the asset's name/description as plain text, to
    decide whether and where to reserve space for it."""

    __tablename__ = "assets"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    # Free-text, curated by the UI (logo | badge | icon | person | background |
    # font | voice_guide | other) but not DB-constrained, so a new kind of asset
    # never needs a migration.
    asset_type: Mapped[str] = mapped_column(String(30))
    # Guidance for when/how this asset should be used (e.g. "Microsoft
    # Solutions Partner silver badge - only for partner-related posts") -
    # required: without it, the Visual Agent has no way to decide whether an
    # asset applies to a given post. Shown to the Image Prompt agent as
    # context, never the file itself.
    description: Mapped[str] = mapped_column(Text)
    file_link: Mapped[str] = mapped_column(String(1000))
    original_filename: Mapped[str | None] = mapped_column(String(300), nullable=True)
    file_extension: Mapped[str | None] = mapped_column(String(20), nullable=True)
    uploaded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SelectedContent(Base):
    """A durable, queryable snapshot of each version the user has chosen for
    a post/platform - decoupled from the mutable Post/PostVersion rows so
    "what did we actually approve" stays answerable even if those rows
    change later (e.g. a new version gets regenerated).

    A post can have MORE THAN ONE chosen version at once (e.g. 2 of its 4
    versions both approved) - one row per post+platform+version, so each
    gets its own row rather than one replacing another. Un-choosing a
    version removes its row."""

    __tablename__ = "selected_content"

    id: Mapped[int] = mapped_column(primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id"))
    topic_id: Mapped[int | None] = mapped_column(ForeignKey("topics.id"), nullable=True)
    platform_id: Mapped[int] = mapped_column(ForeignKey("platforms.id"))
    version_number: Mapped[int] = mapped_column(Integer)
    caption: Mapped[str] = mapped_column(Text)
    hashtags: Mapped[list] = mapped_column(JSON, default=list)
    image_text: Mapped[str] = mapped_column(Text)
    image_brief: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_link: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    chosen_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    chosen_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint(
            "post_id", "platform_id", "version_number", name="uq_selected_content_post_platform_version"
        ),
    )


class ApprovalRequest(Base):
    """One review step for one version. Each version is reviewed on its own, so several versions of a post can have
    open requests at once. Submitting a version files a `marketing` request; when a Marketing reviewer approves it, a
    `director` request follows; when the Director approves that, the version is approved and the post is ready to
    post (see content.py and app/workflow.py). A rejection records the reviewer's comment in `review_note` and sends
    that version back to its creator. Rows are kept after review (status approved/rejected) as the review history; a
    new request can be filed after a rejection."""

    __tablename__ = "approval_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id"))
    platform_id: Mapped[int] = mapped_column(ForeignKey("platforms.id"))
    version_number: Mapped[int] = mapped_column(Integer)
    stage: Mapped[str] = mapped_column(String(20), default="marketing", server_default="marketing")  # marketing|director
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|approved|rejected
    requested_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    requested_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reviewed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_type: Mapped[str] = mapped_column(String(30))  # research | content | image_prompt | visual | edit | enhance | publish
    post_id: Mapped[int | None] = mapped_column(ForeignKey("posts.id"), nullable=True)
    version_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    industry_id: Mapped[int | None] = mapped_column(ForeignKey("industries.id"), nullable=True)
    run_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued | running | succeeded | failed
    tries: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PostAttempt(Base):
    __tablename__ = "post_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    post_platform_id: Mapped[int] = mapped_column(ForeignKey("post_platforms.id"))
    state: Mapped[str] = mapped_column(String(20))  # Sending | Posted | Rejected | Unknown
    response_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    platform_post_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    attempted_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class VideoPostAttempt(Base):
    """One try at posting a saved video on LinkedIn from the app (app/linkedin_video_posting.py), like PostAttempt for
    a post. The upload runs in the background, so `step` says how far a Sending try has got (upload | processing |
    post) and `message` keeps LinkedIn's reason for a Rejected or Unknown one, for the dialog that checks back.
    Added by scripts/add_linkedin_video_posting.py."""

    __tablename__ = "video_post_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    saved_video_id: Mapped[int] = mapped_column(ForeignKey("saved_videos.id", ondelete="CASCADE"), index=True)
    state: Mapped[str] = mapped_column(String(20))  # Sending | Posted | Rejected | Unknown
    step: Mapped[str | None] = mapped_column(String(20), nullable=True)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    response_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    platform_post_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    video_urn: Mapped[str | None] = mapped_column(String(200), nullable=True)  # urn:li:video:... once uploaded
    attempted_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    attempted_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    # Real-world addressing until auth/users exist: user_id becomes the
    # source of truth once sign-in is wired up.
    recipient_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    type: Mapped[str] = mapped_column(String(50))
    message: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # In-app bell notifications (the first real use of this table, auth/
    # users now exist so user_id is the source of truth): read state, and
    # an optional frontend route to open when clicked - e.g. a marketing_head
    # /admin user's "so-and-so requested approval" links to that post.
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    link: Mapped[str | None] = mapped_column(String(500), nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(100))
    entity_type: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Indexed for the Activity log's newest-first pages (scripts/add_linkedin_video_posting.py).
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


# --- The Assistant (backend/agent): chats with a tool-using agent, its runs and traces, and its notebook ------------
# Created by scripts/create_agent_tables.py. A chat is private to the person who started it.


def new_chat_id() -> str:
    """A random UUID: a chat's id in its address, which can't be guessed or counted up."""
    return str(uuid.uuid4())


class AgentConversation(Base):
    """One chat on the Assistant page. `public_id` is its id outside the server (the page's address and the API);
    `id` links its messages, runs and files and never leaves the server. `current_leaf_id` is the newest message of the chat (messages form a tree
    through parent_id, so a reply can later be regenerated as a branch); `summary` replaces the messages up to
    `summary_upto_id` when the chat grows too long for the model (agent/context.py)."""

    __tablename__ = "agent_conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    public_id: Mapped[str] = mapped_column(String(36), unique=True, default=new_chat_id)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(200), default="New chat")
    current_leaf_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_upto_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AgentMessage(Base):
    """A message of a chat. role user | assistant | tool. `content` is a list of blocks (text, tool_use, tool_result;
    agent/llm/types.py); `provider_raw` keeps the model's own output items so they can be sent back unchanged.
    status: complete | pending (a tool message waiting for the answers to ask_user) | stopped."""

    __tablename__ = "agent_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("agent_conversations.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[list] = mapped_column(JSON, default=list)
    provider: Mapped[str | None] = mapped_column(String(30), nullable=True)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    provider_raw: Mapped[list | None] = mapped_column(JSON, nullable=True)
    usage: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="complete")
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AgentRun(Base):
    """One turn of the agent: the model calls and tool calls made to answer one message.
    status: running | done | waiting_user | stopped | error."""

    __tablename__ = "agent_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("agent_conversations.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    trigger_message_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="running")
    model: Mapped[str] = mapped_column(String(100), default="")
    steps: Mapped[int] = mapped_column(Integer, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cached_tokens: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ended_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentTraceEvent(Base):
    """What happened in a run, step by step: each model call (tokens, time, which tools it asked for), each tool call
    (input, output, time), summaries of long chats, chat titles and errors."""

    __tablename__ = "agent_trace_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    type: Mapped[str] = mapped_column(String(30))  # llm_call | tool_call | tool_llm (a tool's pipeline model call) | compaction | title | error
    name: Mapped[str] = mapped_column(String(200), default="")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ContentSetting(Base):
    """A content setting someone changed (content_agent/rules.py SETTINGS: the caption's length, the hashtags, the words
    we avoid and the like), in the Assistant's chat or its notebook; anyone signed in may (24 Dec 2026). Only changed
    values are kept: a setting with no row uses its default (app/content_rules.py). Created by
    scripts/create_agent_tables.py."""

    __tablename__ = "content_settings"

    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[dict | list | int] = mapped_column(JSON)
    updated_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AgentNote(Base):
    """The Assistant's notebook: Marketing's lasting rules, preferences, decisions, facts, name/term corrections and
    open questions, shared by every chat. Anyone (and the Assistant, in someone's chat) can add a note; only a
    Marketing Head, Director or Admin can change or archive one (agent/notebook.py). Archived notes are kept but never
    shown to the model. industry_id None = every industry."""

    __tablename__ = "agent_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    industry_id: Mapped[int | None] = mapped_column(ForeignKey("industries.id"), nullable=True)
    kind: Mapped[str] = mapped_column(String(30))  # rule | preference | decision | fact | glossary | open_question
    title: Mapped[str] = mapped_column(String(300))
    content: Mapped[str] = mapped_column(Text)
    source_refs: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | open | resolved | archived
    created_by: Mapped[str] = mapped_column(String(20), default="person")  # person | assistant
    by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    conversation_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # the chat it was saved in
    updated_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AgentFile(Base):
    """A file someone added to their chat on the Assistant page, as reference material (agent/files.py). Private to
    the chat's owner, like the chat, and deleted with it. The file is kept under data/chat_files/ with a name the
    server made (`stored_path`); `name` and `folder` (the folder it came from, when a folder was added) are only shown,
    never used as a path. `text` is what was read from it at upload (an image's: its description), read back in parts
    (`parts`); `message_id` is the message it was sent with (None until then). status: ready."""

    __tablename__ = "agent_files"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("agent_conversations.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    message_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str] = mapped_column(String(255))
    folder: Mapped[str | None] = mapped_column(String(500), nullable=True)
    kind: Mapped[str] = mapped_column(String(20))  # document | image
    ext: Mapped[str] = mapped_column(String(10))
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    stored_path: Mapped[str] = mapped_column(String(300))
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    parts: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="ready")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # What was read (pages, slides, sheets; whether the text was cut) and, for an image, the tokens of its description.
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
