"""Re-checks the videos the Video Agent already kept with today's scope judge, and removes the ones the user approves.

Since 18 Dec 2026 (Marketing team) the Video Agent keeps only videos in which Microsoft itself presents its product,
service or an update of it, never a customer's, partner's or person's story (scope_judge/scope.py VIDEO_KINDS). Videos
kept before that may be customer stories; this script finds them.

- Default (dry run): reads the industry's kept videos, reads what is said in each one (as a Video Agent run does:
  the stored transcript, else YouTube's subtitles, else its sound turned into text; what is read is stored) and asks
  the scope judge once for all of them (one model call). Prints what would be kept and what would be removed, and
  whether each video was downloaded. Changes no video.
- --remove ID,ID,...: removes exactly those kept videos (the ids the dry run prints), after a JSON backup of their rows
  in backend/_backups/. A downloaded video (Saved videos page) is never removed: deleting its row would delete the
  saved copy's record too. Each removal is written to audit_log ("video_removed"); the video's earlier
  "video_checked" record stays, so no later Video Agent run keeps it again.

Run with: python -m scripts.recheck_kept_videos [--industry IT] [--remove 25,26]
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json

from app.db.models import AuditLog, SavedVideo, Video
from app.db.session import BACKEND_DIR, get_session
from research_agent.config import load_config
from research_agent.llm_client import ResearchLLM
from scope_judge import judge as scope_judge
from video_agent import agent, transcripts
from video_agent.youtube import ChannelVideo

REMOVED_ACTION = "video_removed"
REASON = ("Not a Microsoft product video: the Video Agent keeps only videos in which Microsoft itself presents its "
          "product, service or an update of it, never customer, partner or people stories (Marketing team, "
          "18 Dec 2026). Removed after a re-check by the scope judge.")


def removable(ids: list[int], kept_ids: set[int], downloaded: set[int]) -> tuple[list[int], list[str]]:
    """The ids that may be removed, and why each of the others may not."""
    ok, refused = [], []
    for i in dict.fromkeys(ids):
        if i not in kept_ids:
            refused.append(f"{i}: not a kept video of this industry")
        elif i in downloaded:
            refused.append(f"{i}: downloaded (Saved videos page), so it stays")
        else:
            ok.append(i)
    return ok, refused


def _kept(session, industry_id: int) -> tuple[list[Video], set[int]]:
    rows = session.query(Video).filter(Video.industry_id == industry_id).order_by(Video.id).all()
    ids = [v.id for v in rows]
    downloaded = {r[0] for r in session.query(SavedVideo.video_id).filter(SavedVideo.video_id.in_(ids))}
    return rows, downloaded


def _row(v: Video) -> dict:
    return {
        "id": v.id, "industry_id": v.industry_id, "video_id": v.video_id, "url": v.url, "title": v.title,
        "description": v.description, "duration_seconds": v.duration_seconds, "channel": v.channel,
        "published_at": v.published_at.isoformat() if v.published_at else None,
    }


def dry_run(industry: str, industry_id: int) -> None:
    with get_session() as session:
        rows, downloaded = _kept(session, industry_id)
        videos = [(v.id, ChannelVideo(v.video_id, v.url, v.title, v.description or "", v.published_at, v.channel),
                   v.duration_seconds) for v in rows]
    if not videos:
        print(f"No kept videos for industry {industry}.")
        return
    print(f"Reading what is said in {len(videos)} kept videos, then one scope judge call ...")
    gate = transcripts.SubtitleGate()  # YouTube's subtitles one at a time, none after a refusal
    with concurrent.futures.ThreadPoolExecutor(max_workers=agent.PARALLEL) as pool:
        items = list(pool.map(lambda row: agent.judge_item(row[1], None, gate, row[2]), videos))
    verdicts = scope_judge.judge(ResearchLLM(load_config().azure), items, kind="video")

    remove = []
    print()
    for (row_id, v, _seconds), verdict in zip(videos, verdicts):
        keep = verdict.in_scope
        saved = row_id in downloaded
        if not keep and not saved:
            remove.append(row_id)
        status = "KEEP  " if keep else "STAYS " if saved else "REMOVE"
        print(f"{status} id {row_id:>3} | {'downloaded' if saved else 'not downloaded':<14} | "
              f"{verdict.video_kind or 'no kind'} | {v.title}")
        print(f"        {verdict.reason if keep else verdict.why_left_out()}")
    print()
    print(f"Would remove {len(remove)} of {len(videos)}: {','.join(map(str, remove)) or 'none'}")
    print("(STAYS: out of scope now, but downloaded, so it is left alone.) Nothing was changed.")


def remove(industry: str, industry_id: int, ids: list[int]) -> None:
    with get_session() as session:
        rows, downloaded = _kept(session, industry_id)
        ok, refused = removable(ids, {v.id for v in rows}, downloaded)
        for line in refused:
            print(f"Not removed: {line}")
        chosen = [v for v in rows if v.id in ok]
        if not chosen:
            print("Nothing to remove.")
            return
        done = [(v.id, v.title) for v in chosen]  # (the rows can't be read once deleted and committed)
        backup_dir = BACKEND_DIR / "_backups"
        backup_dir.mkdir(exist_ok=True)
        backup = backup_dir / f"videos_not_microsoft_removed_{dt.datetime.now():%Y%m%d_%H%M%S}.json"
        backup.write_text(json.dumps({"reason": REASON, "videos": [_row(v) for v in chosen]}, indent=2),
                          encoding="utf-8")
        print(f"Backed up {len(chosen)} rows to {backup}")
        for v in chosen:
            session.add(AuditLog(
                user_id=None, action=REMOVED_ACTION, entity_type="video", entity_id=v.video_id,
                details={"industry": industry, "reason": REASON, "title": v.title, "url": v.url, "row_id": v.id},
            ))
            session.delete(v)
        session.flush()
    for row_id, title in done:
        print(f"Removed id {row_id}: {title}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--industry", default="IT")
    parser.add_argument("--remove", help="comma-separated ids from the dry run, e.g. 25,26")
    args = parser.parse_args()
    industry_id = agent._industry_id(args.industry)
    if industry_id is None:
        raise SystemExit(f"Unknown industry '{args.industry}'.")
    if args.remove:
        remove(args.industry, industry_id, [int(i) for i in args.remove.split(",") if i.strip()])
    else:
        dry_run(args.industry, industry_id)


if __name__ == "__main__":
    main()
