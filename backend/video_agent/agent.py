"""The Video Agent: finds the newest regular YouTube videos (never Shorts) that the YouTube sources uploaded in the last
20 days and that are 3 minutes or shorter, inside Dynatech's scope and in which Microsoft itself presents its product,
service or an update of it (never a customer's, partner's or person's story), and saves them (title, YouTube
description, duration and channel name, plus the link, YouTube id and upload date). Topics never come from videos: the
Research Agent reads blogs only.

YouTube is read through the YouTube Data API v3 (video_agent/youtube.py; key in YOUTUBE_API_KEY). One run does the
cheapest checks first, so the paid step only sees videos that can still be kept:

1. Read every YouTube source's channel and its newest regular videos (Data API); Shorts are never read (Marketing
   team). Only uploads from the last 20 days are looked at (MAX_AGE_DAYS; Marketing team, 18 Dec 2026); older ones
   are skipped without any check and without being written down. Newest upload first; videos already saved or
   already turned down are skipped.
2. Title check (free): a title naming an excluded word (hardware, Marketplace...) is left out.
3. Length check: one Data API call gives the batch's lengths; longer than 3 minutes is left out.
4. What is said in the video (video_agent/transcripts.py): the transcript stored by an earlier read, else YouTube's
   subtitles (youtube-transcript-api; the Data API gives captions only to a video's owner), asked for one at a time
   with a pause and not at all after YouTube refused one in this run (YouTube blocks a computer's subtitle requests
   for a while after many of them), else the video's sound turned into text (video_agent/speech.py, when
   AZURE_OPENAI_TRANSCRIBE_DEPLOYMENT is set). What is read is stored, so YouTube is asked once per video. A video of
   3 minutes or less has a short transcript, so the judge reads it directly, with the YouTube description; there is
   no summary step.
5. Scope judge (scope_judge/judge.py): one model call for the whole batch. It also names the kind of video
   (scope_judge/scope.py VIDEO_KINDS): only a product update or a product or service video by Microsoft itself can be
   in scope; a customer story, a person's or community story or anything else is left out, even when it is all
   about a product in scope (Marketing team, 18 Dec 2026). In scope is saved; out of scope is left out with the
   judge's reason.

Steps 2-5 run on small batches, newest first, until the number asked for is saved or the run's budget of videos to
look at (MAX_CHECKS_PER_RUN) is used.

Each decision that is a fact about the video (too long, out of scope, saved) is written to audit_log, so no later run
checks that video again; a step's decisions are written together, in one database transaction. A check that failed
this time (YouTube or the judge unreachable) is not written, so the next run tries again. Only one run per industry
at a time (a Postgres advisory lock).

Process log: every run writes a step-by-step log (every step, the judge's instructions, input and raw answer, each
decision, and the YouTube quota used) to backend/video_agent_logs/video_agent_<time>_<industry>.log, so runs can be
compared.
"""
from __future__ import annotations

import concurrent.futures
import contextlib
import dataclasses
import hashlib
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.db.models import AuditLog, Industry
from app.db.models import Video as VideoRow
from app.db.session import BACKEND_DIR, engine, get_session
from research_agent import trace
from research_agent.config import ResearchConfig
from research_agent.fetchers._http import FetchError
from research_agent.llm_client import LLMRankingError, ResearchLLM
from research_agent.sources import load_sources
from scope_judge import judge as scope_judge
from scope_judge.scope import EXCLUDED_WORDS, KEPT_VIDEO_KINDS, excluded_area

from . import speech, transcripts
from .youtube import (
    DAILY_QUOTA_UNITS,
    MISSING_KEY_MESSAGE,
    UPLOADS_PER_CHANNEL,
    ChannelVideo,
    YouTubeAccessError,
    YouTubeClient,
)
from .youtube import api_key as youtube_api_key

logger = logging.getLogger(__name__)

MAX_DURATION_SECONDS = 180  # 3 minutes
MAX_AGE_DAYS = 20  # only videos uploaded in the last 20 days (Marketing team, 18 Dec 2026)
DEFAULT_VIDEOS_PER_RUN = 3
MAX_VIDEOS_PER_RUN = 10
MAX_CHECKS_PER_RUN = 40  # videos looked at in one run at most, so a run's cost stays bounded
PARALLEL = 4  # videos prepared at a time; YouTube's subtitles are still asked for one at a time (SubtitleGate)
# What the judge reads about one video. 3 minutes of speech is about 2,000-3,000 characters of subtitles.
SUBTITLE_CHARS_FOR_JUDGE = 3800
DESCRIPTION_CHARS_FOR_JUDGE = 1500

DECISION_ACTION = "video_checked"  # audit_log.action of a decision about one video

LOG_DIR = BACKEND_DIR / "video_agent_logs"  # one process log per run


@dataclass
class VideoRunResult:
    industry: str
    status: str  # ok | no_new | no_match | failed | in_progress
    requested: int
    message: str = ""
    videos: list[dict] = field(default_factory=list)  # saved by this run, as the Video Agent page lists them
    new_count: int = 0  # videos in the feeds that were never checked before
    checked_count: int = 0  # of those, looked at by this run
    left_out: list[dict] = field(default_factory=list)  # {title, url, reason}
    skipped_sources: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    log_file: str | None = None  # this run's process log (None only if the file couldn't be created)
    youtube_api_calls: int = 0  # YouTube Data API calls of this run (1 quota unit each)


@dataclass
class Decision:
    """One decision about one video, written to the database with the rest of its step."""

    video: ChannelVideo
    decision: str  # saved | too_long | out_of_scope
    reason: str
    duration: int | None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def video_sources(sources: list) -> list:
    """The sources the Video Agent reads: the YouTube (video) sources only."""
    return [s for s in sources if s.source_type == "video"]


def format_duration(seconds: int) -> str:
    return f"{seconds // 60}:{seconds % 60:02d}"


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _secs(started: float) -> str:
    return f"{time.monotonic() - started:.1f} s"


def _day(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d %H:%M UTC") if value else "no date"


def _cut(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit].rstrip() + " [... the rest was cut]"


# ------------------------------------------------------------------------------------- what the judge reads

def judge_item(video: ChannelVideo, notes: list[str] | None = None, gate: transcripts.SubtitleGate | None = None,
               duration_seconds: int | None = None) -> scope_judge.JudgeItem:
    """What the judge reads about one video: what is said in it (video_agent/transcripts.py: stored, YouTube's
    subtitles or its sound turned into text) and its YouTube description. Never raises: a transcript that doesn't
    exist, or couldn't be read this time, is said so. `gate`: the run's pacing of YouTube subtitle requests. `notes`
    collects process-log lines, if given."""

    def note(line: str) -> None:
        if notes is not None:
            notes.append(line)

    started = time.monotonic()
    label = "subtitles"
    try:
        said = transcripts.keep_transcript(video.url, duration_seconds, gate=gate)
    except FetchError as exc:
        logger.warning("What is said in %s could not be read: %s", video.url, exc)
        note(f"  '{video.title}': subtitles couldn't be read this time ({exc}, {_secs(started)}); "
             "the judge reads the title and YouTube description")
        spoken = "(the subtitles couldn't be read)"
    else:
        if said.available:
            if said.source == transcripts.SOUND:
                label = "what is said (its sound, turned into text)"
                note(f"  '{video.title}': {said.note}; its sound was turned into text instead "
                     f"({len(said.text):,} characters, {_secs(started)})")
            elif said.source == transcripts.STORED:
                note(f"  '{video.title}': transcript stored by an earlier read, YouTube not asked "
                     f"({len(said.text):,} characters, {_secs(started)})")
            else:
                note(f"  '{video.title}': subtitles found ({said.language or 'language not given'}, "
                     f"{len(said.text):,} characters, {_secs(started)})")
            if len(said.text) > SUBTITLE_CHARS_FOR_JUDGE:
                note(f"      cut to the first {SUBTITLE_CHARS_FOR_JUDGE:,} characters for the judge")
            spoken = _cut(said.text, SUBTITLE_CHARS_FOR_JUDGE)
        else:
            why = said.note or "YouTube has no subtitles for it"
            if said.source == transcripts.STORED:
                why += " (stored by an earlier read)"
            note(f"  '{video.title}': {why} ({_secs(started)}); the judge reads the title and YouTube description")
            spoken = "(YouTube has no subtitles for this video)"
    description = _cut(video.description, DESCRIPTION_CHARS_FOR_JUDGE) or "(no description)"
    return scope_judge.JudgeItem(video.title, [(label, spoken), ("YouTube description", description)])


def _prepare(video: ChannelVideo, seconds: int | None,
             gate: transcripts.SubtitleGate) -> tuple[scope_judge.JudgeItem, list[str]]:
    notes: list[str] = []
    return judge_item(video, notes, gate, seconds), notes


def _speech_line() -> str:
    """The process log's word on the fallback to the video's sound."""
    settings = speech.config()
    if settings is None:
        return (f"Speech-to-text is off ({speech.DEPLOYMENT_ENV} is not set in backend/.env): a video whose subtitles "
                "can't be read is judged by its title and description.")
    return (f"When YouTube has no subtitles for a video, or refuses them, its sound is turned into text "
            f"(speech-to-text deployment '{settings.deployment}').")


# ------------------------------------------------------------------------------------------------- database

@contextlib.contextmanager
def _run_lock(industry: str):
    digest = hashlib.sha256(f"videos:{industry.strip().lower()}".encode()).digest()
    key = int.from_bytes(digest[:8], "big", signed=True)
    conn = engine.connect()
    try:
        acquired = conn.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": key}).scalar()
        yield bool(acquired)
        if acquired:
            conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
    finally:
        conn.close()


def _industry_id(industry: str) -> int | None:
    with get_session() as session:
        row = session.query(Industry).filter_by(name=industry).one_or_none()
        return row.id if row else None


def _already_checked(industry_id: int, video_ids: list[str]) -> set[str]:
    """Videos saved for this industry, or turned down by an earlier run."""
    if not video_ids:
        return set()
    with get_session() as session:
        saved = session.query(VideoRow.video_id).filter(
            VideoRow.industry_id == industry_id, VideoRow.video_id.in_(video_ids)
        )
        decided = session.query(AuditLog.entity_id).filter(
            AuditLog.action == DECISION_ACTION, AuditLog.entity_id.in_(video_ids)
        )
        return {r[0] for r in saved.all()} | {r[0] for r in decided.all()}


def video_item(row: VideoRow) -> dict:
    """A video as the Video Agent page lists it."""
    return {
        "id": row.id,
        "video_id": row.video_id,
        "title": row.title,
        "description": row.description,
        "duration_seconds": row.duration_seconds,
        "channel": row.channel,
        "url": row.url,
        "published_at": row.published_at.isoformat() if row.published_at else None,
    }


def _write(industry: str, industry_id: int, user_id: int | None, decisions: list[Decision]) -> list[dict]:
    """Writes one step's decisions in one database transaction: a videos row for each kept video and an audit_log
    record for every decision, so later runs skip these videos. Returns the kept videos as the page lists them."""
    if not decisions:
        return []
    with get_session() as session:
        rows = []
        for d in decisions:
            v = d.video
            if d.decision == "saved":
                row = VideoRow(
                    industry_id=industry_id, video_id=v.video_id, url=v.url, title=v.title,
                    description=v.description or None, duration_seconds=d.duration, channel=v.channel,
                    published_at=v.published_at,
                )
                session.add(row)
                rows.append(row)
            session.add(AuditLog(
                user_id=user_id, action=DECISION_ACTION, entity_type="video", entity_id=v.video_id,
                details={"industry": industry, "decision": d.decision, "reason": d.reason, "title": v.title,
                         "url": v.url, "duration_seconds": d.duration},
            ))
        session.flush()
        return [video_item(r) for r in rows]


# ---------------------------------------------------------------------------------------------- process log

def _process_log(industry: str):
    """This run's process log file (a new one for every run). None if it can't be created: the run goes on."""
    return trace.run_log(LOG_DIR, trace.file_stem("video_agent", industry))


# ------------------------------------------------------------------------------------------------- the run

def _read_channels(client: YouTubeClient, sources: list) -> tuple[list[ChannelVideo], list[dict]]:
    """Every upload the YouTube sources' channels list, one entry per video, newest first; and the sources that could
    not be read. Raises YouTubeAccessError when the API refuses the key or the quota is used up."""
    skipped: list[dict] = []
    readable = []
    for s in sources:
        if s.auto_fetchable:
            readable.append(s)
        else:
            skipped.append({"url": s.url, "category": s.category, "reason": "manual-only source; not read automatically"})
            trace.log("  SKIP  %s (%s): manual-only source, not read automatically", s.category, s.url)
    if not readable:
        return [], skipped

    def read(source):
        started = time.monotonic()
        try:
            return client.channel_videos(source), None, None, _secs(started)
        except YouTubeAccessError as exc:
            return [], None, exc, _secs(started)
        except FetchError as exc:
            reason = str(exc)
        except Exception as exc:  # one broken channel must not stop the others
            logger.exception("Reading a YouTube channel failed: %s", source.url)
            reason = f"could not read the channel ({type(exc).__name__})"
        logger.warning("YouTube source unreadable (%s): %s", source.url, reason)
        return [], {"url": source.url, "category": source.category, "reason": reason}, None, _secs(started)

    found: list[ChannelVideo] = []
    refused: YouTubeAccessError | None = None
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(PARALLEL, len(readable))) as pool:
        for source, (videos, skip, access, took) in zip(readable, pool.map(read, readable)):
            found.extend(videos)
            if access:
                refused = refused or access
                trace.log("  FAIL  %s (%s): %s [%s]", source.category, source.url, access, took)
            elif skip:
                skipped.append(skip)
                trace.log("  FAIL  %s (%s): %s [%s]", source.category, source.url, skip["reason"], took)
            else:
                newest = max((v.published_at for v in videos if v.published_at), default=None)
                channel = videos[0].channel if videos else "?"
                trace.log("  read  source '%s' = YouTube channel '%s': %d uploads, newest %s [%s]", source.category,
                          channel, len(videos), _day(newest), took)
    if refused:
        raise refused

    unique: dict[str, ChannelVideo] = {}
    for v in found:
        unique.setdefault(v.video_id, v)
    if len(unique) < len(found):
        trace.log("  %s in more than one feed; each is looked at once.",
                  _plural(len(found) - len(unique), "upload appears", "uploads appear"))
    oldest = datetime.min.replace(tzinfo=timezone.utc)
    return sorted(unique.values(), key=lambda v: v.published_at or oldest, reverse=True), skipped


def run_video_agent(
    config: ResearchConfig, industry: str, count: int = DEFAULT_VIDEOS_PER_RUN, user_id: int | None = None
) -> VideoRunResult:
    count = max(1, min(MAX_VIDEOS_PER_RUN, int(count)))
    result = VideoRunResult(industry=industry, status="failed", requested=count)

    with _run_lock(industry) as acquired:
        if not acquired:
            result.status = "in_progress"
            result.message = "The Video Agent is already running for this industry. Try again shortly."
            return result

        with _process_log(industry) as log_path:
            if log_path is not None:
                result.log_file = log_path.relative_to(BACKEND_DIR.parent).as_posix()
            started = time.monotonic()
            key = youtube_api_key()
            client = YouTubeClient(key, config.request_timeout_seconds) if key else None
            try:
                _run(config, industry, count, user_id, result, client)
            except Exception as exc:
                trace.log("The run stopped with an unexpected error: %s: %s", type(exc).__name__, exc)
                raise
            finally:
                result.youtube_api_calls = client.calls if client else 0
                trace.log("")
                trace.log("=== Result: %s. %s (took %s) ===", result.status, result.message, _secs(started))
                trace.log("YouTube Data API: %s this run = %s of the %s a day.",
                          _plural(result.youtube_api_calls, "call", "calls"),
                          _plural(result.youtube_api_calls, "quota unit", "quota units"), f"{DAILY_QUOTA_UNITS:,}")
                if result.warnings:
                    trace.log("Warnings:\n%s", trace.indent("\n".join(result.warnings)))
        return result


def _run(config: ResearchConfig, industry: str, count: int, user_id: int | None, result: VideoRunResult,
         client: YouTubeClient | None) -> None:
    trace.log("=== Video Agent run: industry %s, keep up to %s, started %s IST ===", industry,
              _plural(count, "video", "videos"), datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    trace.log("Rules: only uploads from the last %d days, newest first; Shorts are never read; keep only videos of "
              "%s or shorter that the scope "
              "judge finds inside Dynatech's scope and of one of these kinds: %s (Microsoft's own product videos, "
              "never customer stories); look at %d videos at most in one run.",
              MAX_AGE_DAYS, format_duration(MAX_DURATION_SECONDS), ", ".join(KEPT_VIDEO_KINDS), MAX_CHECKS_PER_RUN)

    industry_id = _industry_id(industry)
    if industry_id is None:
        result.message = f"Unknown industry '{industry}'."
        trace.log("Stopped: %s", result.message)
        return

    sources = video_sources(load_sources(config, industry))
    if not sources:
        result.message = f"No YouTube sources set up for industry '{industry}'. Add YouTube channels on the Sources page."
        trace.log("Stopped: %s", result.message)
        return

    try:
        llm = ResearchLLM(config.azure)
    except LLMRankingError as exc:
        result.message = str(exc)
        trace.log("Stopped: the model client could not be set up (%s).", exc)
        return

    if client is None:
        result.message = MISSING_KEY_MESSAGE
        trace.log("Stopped: %s", result.message)
        return

    trace.log("")
    trace.log("STEP 1  Read %s through the YouTube Data API (blog and eBook sources are not read): the channel "
              "(channels.list) and its newest %d regular videos with title, link, description and upload date "
              "(playlistItems.list on the channel's list of regular videos, so Shorts are never read).",
              _plural(len(sources), "YouTube source", "YouTube sources"), UPLOADS_PER_CHANNEL)
    step = time.monotonic()
    try:
        feed, result.skipped_sources = _read_channels(client, sources)
    except YouTubeAccessError as exc:
        result.message = str(exc)
        trace.log("Stopped: %s", result.message)
        return
    trace.log("  %s from the channels [%s]", _plural(len(feed), "different upload", "different uploads"), _secs(step))
    if not feed:
        result.message = "None of the YouTube sources could be read this time."
        trace.log("Stopped: %s", result.message)
        return

    cutoff = _now() - timedelta(days=MAX_AGE_DAYS)
    recent = [v for v in feed if v.published_at is not None and v.published_at >= cutoff]
    trace.log("  %d of them were uploaded in the last %d days (since %s); the %d older ones (or with no upload date) "
              "are not looked at.", len(recent), MAX_AGE_DAYS, _day(cutoff), len(feed) - len(recent))
    if not recent:
        result.status = "no_new"
        result.message = (f"No new videos. None of your YouTube sources uploaded a regular video in the last "
                          f"{MAX_AGE_DAYS} days.")
        trace.log("Stopped: %s", result.message)
        return

    checked = _already_checked(industry_id, [v.video_id for v in recent])
    pending = [v for v in recent if v.video_id not in checked]
    result.new_count = len(pending)
    trace.log("  %d of them were decided by an earlier run (kept or left out) and are skipped; %d are new.",
              len(recent) - len(pending), len(pending))
    if not pending:
        result.status = "no_new"
        result.message = (f"No new videos. All {len(recent)} videos your YouTube sources uploaded in the last "
                          f"{MAX_AGE_DAYS} days were checked before.")
        trace.log("Stopped: %s", result.message)
        return
    trace.log("  Newest new upload: %s; oldest: %s.", _day(pending[0].published_at), _day(pending[-1].published_at))

    def write(decisions: list[Decision], what: str) -> list[dict]:
        """Writes a step's decisions; on failure, warns (they are not recorded, so the next run checks them again)."""
        if not decisions:
            return []
        step = time.monotonic()
        try:
            kept = _write(industry, industry_id, user_id, decisions)
        except Exception as exc:
            logger.exception("Writing the Video Agent's decisions failed")
            result.warnings.append(f"Couldn't save {what} ({type(exc).__name__}); the next run checks these videos again.")
            trace.log("  ERROR  couldn't write %s to the database (%s)", what, type(exc).__name__)
            return []
        trace.log("  Written to the database in one go: %s, %s [%s]", _plural(len(kept), "kept video", "kept videos"),
                  _plural(len(decisions), "decision", "decisions"), _secs(step))
        return kept

    batch_no = 0
    judge_failed = False
    gate = transcripts.SubtitleGate()  # this run's YouTube subtitle requests
    youtube_refused: str | None = None
    while pending and len(result.videos) < count and result.checked_count < MAX_CHECKS_PER_RUN:
        batch_no += 1
        need = count - len(result.videos)
        size = min(max(need * 3, 4), MAX_CHECKS_PER_RUN - result.checked_count)
        batch, pending = pending[:size], pending[size:]
        result.checked_count += len(batch)

        trace.log("")
        trace.log("---------------- BATCH %d: the next %d new videos, newest first (still need %d; batch size = "
                  "3 x what is still needed, at least 4) ----------------", batch_no, len(batch), need)
        for v in batch:
            trace.log("  %s | %s | %s | %s", _day(v.published_at), v.channel, v.title, v.url)

        # 2. Title check (free).
        trace.log("STEP 2  Title check (free, no model): a title naming one of these words is left out: %s",
                  "; ".join(f"{', '.join(words)} ({area})" for area, words in EXCLUDED_WORDS.items()))
        decided: list[Decision] = []
        titled = []
        for v in batch:
            hit = excluded_area(v.title)
            if hit:
                trace.log("  OUT   %s: '%s' is an excluded word", v.title, hit[1])
                decided.append(Decision(v, "out_of_scope", f"{hit[0]}: '{hit[1]}' in the title", None))
            else:
                trace.log("  pass  %s", v.title)
                titled.append(v)

        # 3. Length check: one Data API call for the whole batch.
        trace.log("STEP 3  Length, from the YouTube Data API (videos.list, one call for up to 50 videos; it also "
                  "gives the full description); longer than %s is left out", format_duration(MAX_DURATION_SECONDS))
        step = time.monotonic()
        short: list[tuple[ChannelVideo, int]] = []
        info = {}
        refused: YouTubeAccessError | None = None
        if titled:
            try:
                info = client.details([v.video_id for v in titled])
            except YouTubeAccessError as exc:
                refused = exc
                youtube_refused = str(exc)
                result.warnings.append(f"{exc} The next run checks these videos again.")
                trace.log("  The YouTube Data API refused the call (%s). These videos are not decided; the run stops "
                          "here.", exc)
            except FetchError as exc:
                result.warnings.append(f"Couldn't read the length of {_plural(len(titled), 'video', 'videos')} this "
                                       f"time ({exc}); the next run tries again.")
                trace.log("  ????  the lengths couldn't be read (%s); these videos are not decided, the next run tries "
                          "again", exc)
                titled = []
        if refused:
            titled = []
        for v in titled:
            details = info.get(v.video_id)
            if details is None:
                result.warnings.append(f"YouTube gave no details for '{v.title}' (private or removed?); the next run "
                                       "tries again.")
                trace.log("  ????  %s: YouTube gives no details for it (private or removed?); not decided", v.title)
            elif details.duration_seconds is None:
                trace.log("  wait  %s: %s, no length yet; not decided, the next run tries again", v.title,
                          "live now" if details.live == "live" else "upcoming" if details.live == "upcoming"
                          else "YouTube gives no length")
            elif details.duration_seconds > MAX_DURATION_SECONDS:
                seconds = details.duration_seconds
                trace.log("  OUT   %s: %s, too long", v.title, format_duration(seconds))
                decided.append(Decision(v, "too_long", f"Longer than 3 minutes ({format_duration(seconds)})", seconds))
            else:
                trace.log("  pass  %s: %s", v.title, format_duration(details.duration_seconds))
                full = dataclasses.replace(v, description=details.description or v.description)
                short.append((full, details.duration_seconds))
        trace.log("  [%s]", _secs(step))
        for d in decided:
            result.left_out.append({"title": d.video.title, "url": d.video.url, "reason": d.reason})
        write(decided, "the title and length decisions")
        if refused:
            break
        if not short:
            trace.log("  No video in this batch is short enough; next batch.")
            continue

        # 4. What is said in each video, then 5. one judge call for the batch.
        trace.log("STEP 4  What is said in the %d short videos: the stored transcript, else YouTube's subtitles (asked "
                  "for one at a time, %s s apart, and not at all after YouTube refused one in this run). %s The judge "
                  "reads it directly (up to %s characters each) with the YouTube description (up to %s); no summary "
                  "step.", len(short), f"{gate.pause:g}", _speech_line(), f"{SUBTITLE_CHARS_FOR_JUDGE:,}",
                  f"{DESCRIPTION_CHARS_FOR_JUDGE:,}")
        step = time.monotonic()
        with concurrent.futures.ThreadPoolExecutor(max_workers=PARALLEL) as pool:
            prepared = list(pool.map(lambda pair: _prepare(pair[0], pair[1], gate), short))
        for _item, notes in prepared:
            for line in notes:
                trace.log(line)
        trace.log("  [%s]", _secs(step))
        items = [item for item, _notes in prepared]

        trace.log("STEP 5  Scope judge: one model call for the %d videos of this batch", len(items))
        step = time.monotonic()
        try:
            verdicts = scope_judge.judge(llm, items, kind="video")
        except LLMRankingError as exc:
            result.warnings.append(f"The scope judge couldn't be reached ({exc}); the next run tries these videos again.")
            trace.log("  The judge couldn't be reached (%s). These videos are not decided; the run stops here.", exc)
            judge_failed = True
            break
        trace.log("  [%s]", _secs(step))

        trace.log("STEP 6  Decisions (each one is written to audit_log as '%s', so no later run checks the video "
                  "again)", DECISION_ACTION)
        judged: list[Decision] = []
        room = count - len(result.videos)
        for (v, seconds), verdict in zip(short, verdicts):
            if not verdict.in_scope:
                trace.log("  LEFT OUT   %s: %s", v.title, verdict.why_left_out())
                judged.append(Decision(v, "out_of_scope", verdict.why_left_out(), seconds))
                result.left_out.append({"title": v.title, "url": v.url, "reason": verdict.why_left_out()})
            elif room > 0:
                trace.log("  KEEP       %s (%s, %s)", v.title, format_duration(seconds), v.channel)
                judged.append(Decision(v, "saved", verdict.reason, seconds))
                room -= 1
            else:  # in scope beyond the number asked for: left for the next run
                trace.log("  NOT NEEDED %s: in scope, but %s already kept. Not written down, so the next run can "
                          "keep it.", v.title, _plural(count, "video is", "videos are"))
        result.videos.extend(write(judged, "this batch's kept videos and decisions"))

    if len(result.videos) >= count:
        why = "the number asked for is kept"
    elif youtube_refused:
        why = "the YouTube Data API refused the call"
    elif judge_failed:
        why = "the scope judge couldn't be reached"
    elif not pending:
        why = "no new videos are left"
    else:
        why = f"the budget of {MAX_CHECKS_PER_RUN} videos to look at is used"
    trace.log("")
    trace.log("Stopped looking: %s. %s not looked at; %s for the next run.", why,
              _plural(len(pending), "new video was", "new videos were"), "it waits" if len(pending) == 1 else "they wait")
    trace.log("YouTube subtitle requests in this run: %d%s.", gate.asked,
              f" (YouTube refused one: {gate.blocked}; none was asked after that)" if gate.blocked else "")
    if gate.blocked:
        result.warnings.append(
            "YouTube refused subtitle requests during this run, so they weren't asked for again. "
            + ("The videos it refused were judged from their sound, turned into text." if speech.enabled() else
               f"The videos it refused were judged by their title and YouTube description only (set "
               f"{speech.DEPLOYMENT_ENV} in backend/.env to turn their sound into text instead).")
        )

    saved = len(result.videos)
    if saved:
        result.status = "ok"
        result.message = f"Saved {saved} {'video' if saved == 1 else 'videos'}" + (
            f", left out {len(result.left_out)}." if result.left_out else "."
        )
    elif youtube_refused:
        result.message = youtube_refused  # status stays "failed": the key or the quota needs a look
    else:
        result.status = "no_match"
        result.message = (
            f"Checked {result.checked_count} new {'video' if result.checked_count == 1 else 'videos'}; "
            "none was 3 minutes or shorter and a Microsoft product video inside Dynatech's scope."
        )
