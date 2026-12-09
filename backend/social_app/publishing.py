import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import job_lock
from .meta import MetaError
from .content_safety import release_problem
from .models import AuditEntry, InboxItem, Media, Post, Setting
from .posts import PostStatus, move

PER_PLATFORM_HOURLY_LIMIT = 1


class PublishClient(Protocol):
    def publish(self, platform: str, caption: str, image_url: str, media_type: str | None = None,
                audio_id: str | None = None, keep_video_sound: bool = False) -> str: ...


@dataclass(frozen=True)
class PublishReport:
    skipped: str | None
    published: int
    failed: int
    deferred: int
    dry_run: bool


def _published_within(session: Session, platform: str, since: datetime) -> int:
    posts = session.scalars(select(Post).where(Post.status == PostStatus.PUBLISHED.value,
                                               Post.updated_at >= since)).all()
    return sum(1 for post in posts if platform in post.platforms)


def _within_limits(session: Session, post: Post, now: datetime) -> bool:
    since = now - timedelta(hours=1)
    return all(_published_within(session, p, since) < PER_PLATFORM_HOURLY_LIMIT for p in post.platforms)


def _paused(session: Session) -> bool:
    row = session.get(Setting, "posting_paused")
    return bool(row and row.value_json)


def _alert(session: Session, post: Post, detail: str) -> None:
    session.add(InboxItem(kind="publish_failed", source_ref=f"post:{post.id}", detail=detail))
    session.add(AuditEntry(actor="system", action="publish_failed", target=f"post:{post.id}",
                           detail_json={"error": detail}))


def run_publishing(
    session: Session,
    client: PublishClient,
    image_url_for: Callable[[int], str],
    now: datetime,
    *,
    dry_run: bool,
    video_url_for: Callable | None = None,
) -> PublishReport:
    """Publish approved posts whose time has come. Overdue posts go out on the next run. In dry-run mode the
    job records what it would publish and changes nothing else."""
    if _paused(session):
        return PublishReport(skipped="posting is paused", published=0, failed=0, deferred=0, dry_run=dry_run)

    owner = uuid.uuid4().hex
    if not job_lock.acquire(session, "publishing", owner=owner):
        return PublishReport(skipped="a publishing run is already in progress", published=0, failed=0,
                             deferred=0, dry_run=dry_run)
    published = failed = deferred = 0
    try:
        due = session.scalars(
            select(Post).where(Post.status == PostStatus.APPROVED.value, Post.scheduled_at <= now)
            .order_by(Post.scheduled_at)).all()
        for post in due:
            if not _within_limits(session, post, now):
                deferred += 1
                continue
            if dry_run:
                session.add(AuditEntry(actor="system", action="dry_run_publish", target=f"post:{post.id}",
                                       detail_json={"platforms": post.platforms}))
                session.commit()
                continue
            if not post.media_ids:
                post.status = move(post.status, PostStatus.NEEDS_HUMAN).value
                post.flag_reason = "no media attached"
                _alert(session, post, "no media attached")
                session.commit()
                continue

            media = session.get(Media, post.media_ids[0])
            problem = None if media is None else release_problem(media.people_present, media.has_release)
            if media is None or problem:
                reason = f"media {post.media_ids[0]} cannot be published: {problem or 'not found'}"
                post.status = move(post.status, PostStatus.NEEDS_HUMAN).value
                post.flag_reason = reason
                _alert(session, post, reason)
                session.commit()
                continue

            post.status = move(post.status, PostStatus.SCHEDULED).value
            session.commit()
            first = session.get(Media, post.media_ids[0]) if post.media_ids else None
            is_video = first is not None and first.kind == "video"
            image_url = video_url_for(post) if is_video and video_url_for else image_url_for(post)
            ids: dict[str, str] = {}
            errors: dict[str, str] = {}
            for platform in post.platforms:
                try:
                    if is_video and video_url_for:
                        # With a voice-over, any music has to play quietly under the video's own sound.
                        extra = {"keep_video_sound": True} if post.source_refs.get("voiceover") else {}
                        ids[platform] = client.publish(platform, post.caption, image_url, media_type="REELS",
                                                       audio_id=post.source_refs.get("audio_id"), **extra)
                    else:
                        ids[platform] = client.publish(platform, post.caption, image_url)
                except MetaError as exc:
                    errors[platform] = str(exc)
            post.platform_post_ids = ids
            if errors:
                post.status = move(post.status, PostStatus.FAILED).value
                post.error = json.dumps(errors)
                _alert(session, post, post.error)
                failed += 1
            else:
                post.status = move(post.status, PostStatus.PUBLISHED).value
                session.add(AuditEntry(actor="system", action="publish", target=f"post:{post.id}",
                                       detail_json={"platform_post_ids": ids}))
                published += 1
            session.commit()
        return PublishReport(skipped=None, published=published, failed=failed, deferred=deferred, dry_run=dry_run)
    finally:
        job_lock.release(session, "publishing", owner=owner)
