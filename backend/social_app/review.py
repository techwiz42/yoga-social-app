from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .content_safety import flag_reason, unsupported_times
from .models import AuditEntry, ClassRecord, Media, Post, Setting
from .posts import PostStatus, move

DEFAULT_AUTO_APPROVE_DAYS = 7


class ReviewError(Exception):
    pass


def auto_approve_days(session: Session) -> int:
    row = session.get(Setting, "auto_approve_days")
    return int(row.value_json) if row is not None else DEFAULT_AUTO_APPROVE_DAYS


def caption_problem(session: Session, post: Post, caption: str) -> str | None:
    reason = flag_reason(caption)
    if reason is not None:
        return reason
    if post.source_refs.get("class_date"):
        class_date = post.source_refs["class_date"]
        allowed = {c.time for c in session.scalars(select(ClassRecord).where(ClassRecord.date == class_date)).all()
                   if c.time}
    else:
        allowed = {c.time for c in session.scalars(select(ClassRecord)).all() if c.time}
    unknown = unsupported_times(caption, allowed)
    return f"states a time not in the class record: {', '.join(unknown)}" if unknown else None


def _set(post: Post, target: PostStatus, reason: str | None = None) -> None:
    post.status = move(post.status, target).value
    if reason is not None:
        post.flag_reason = reason


def approve(session: Session, post: Post, actor: str) -> None:
    if post.status == PostStatus.NEEDS_HUMAN.value:
        raise ReviewError("this post is held for a human; resolve the reason before approving")
    if post.scheduled_at is None:
        raise ReviewError("set a publish date before approving this post")
    _set(post, PostStatus.APPROVED)
    session.add(AuditEntry(actor=actor, action="approve", target=f"post:{post.id}"))
    session.commit()


def approve_month(session: Session, month: str, actor: str) -> int:
    """Approve every draft of a batch in one step. Posts held for a human are left alone."""
    drafts = session.scalars(select(Post).where(Post.status == PostStatus.DRAFT.value,
                                                Post.scheduled_at.is_not(None),
                                                Post.source_refs["batch"].as_string() == month)).all()
    for post in drafts:
        _set(post, PostStatus.APPROVED)
    session.add(AuditEntry(actor=actor, action="approve_month", target=f"month:{month}",
                           detail_json={"count": len(drafts)}))
    session.commit()
    return len(drafts)


def skip(session: Session, post: Post, actor: str) -> None:
    _set(post, PostStatus.SKIPPED)
    session.add(AuditEntry(actor=actor, action="skip", target=f"post:{post.id}"))
    session.commit()


DELETABLE = (PostStatus.DRAFT.value, PostStatus.NEEDS_HUMAN.value, PostStatus.APPROVED.value,
             PostStatus.FAILED.value, PostStatus.SKIPPED.value)


def delete_post(session: Session, post: Post, actor: str) -> None:
    """Remove a post from the lists. It is skipped first, so it can never go out. Posts that are scheduled or already
    published are not deleted here: they must be dealt with on Instagram."""
    if post.status not in DELETABLE:
        raise ReviewError(f"a {post.status} post cannot be deleted here")
    if post.status != PostStatus.SKIPPED.value:
        _set(post, PostStatus.SKIPPED)
    post.hidden = True
    session.add(AuditEntry(actor=actor, action="delete_post", target=f"post:{post.id}"))
    session.commit()


def delete_waiting(session: Session, month: str, actor: str) -> int:
    """Delete every draft of a month that is waiting for approval. Other posts are left alone."""
    drafts = session.scalars(select(Post).where(Post.status == PostStatus.DRAFT.value, Post.hidden.is_(False),
                                                Post.source_refs["batch"].as_string() == month)).all()
    for post in drafts:
        delete_post(session, post, actor)
    return len(drafts)


def edit(session: Session, post: Post, caption: str, hashtags: list[str], actor: str) -> None:
    if post.status not in (PostStatus.DRAFT.value, PostStatus.APPROVED.value, PostStatus.NEEDS_HUMAN.value):
        raise ReviewError(f"a {post.status} post cannot be edited")
    problem = caption_problem(session, post, caption)
    post.caption = caption
    post.hashtags = list(hashtags)
    if problem is not None:
        post.status = move(post.status, PostStatus.NEEDS_HUMAN).value
        post.flag_reason = problem
    elif post.status == PostStatus.NEEDS_HUMAN.value:
        post.status = move(post.status, PostStatus.DRAFT).value
        post.flag_reason = None
    elif post.status == PostStatus.APPROVED.value:
        post.status = move(post.status, PostStatus.DRAFT).value
    session.add(AuditEntry(actor=actor, action="edit", target=f"post:{post.id}",
                           detail_json={"reheld": problem is not None}))
    session.commit()


def swap_media(session: Session, post: Post, media_ids: list[int], actor: str) -> None:
    # A post that was a reel made from a photo is no longer that once its picture is changed.
    if post.source_refs and "reel_from_photo" in post.source_refs:
        post.source_refs = {k: v for k, v in post.source_refs.items() if k != "reel_from_photo"}
    # A voice-over is timed to its picture, so a different one drops it.
    if list(media_ids) != list(post.media_ids or []) and (post.source_refs or {}).get("voiceover"):
        post.source_refs = {k: v for k, v in post.source_refs.items() if k != "voiceover"}
    if not media_ids:
        raise ReviewError("a post needs at least one photo")
    for media_id in media_ids:
        media = session.get(Media, media_id)
        if media is None:
            raise ReviewError(f"photo {media_id} does not exist")
        if media.score is None and media.kind != "video":
            raise ReviewError(f"photo {media_id} has not been scored yet")
    post.media_ids = list(media_ids)
    if post.status == PostStatus.APPROVED.value:
        _set(post, PostStatus.DRAFT)
    session.add(AuditEntry(actor=actor, action="swap_media", target=f"post:{post.id}",
                           detail_json={"media_ids": list(media_ids)}))
    session.commit()


def set_release(session: Session, media: Media, released: bool, actor: str) -> None:
    media.has_release = released
    session.add(AuditEntry(actor=actor, action="set_release", target=f"media:{media.id}",
                           detail_json={"released": released}))
    session.commit()


def auto_approve(session: Session, now: datetime) -> int:
    """Unflagged drafts the instructor has not acted on for the configured number of days become approved.
    Posts held for a human never do."""
    cutoff = now - timedelta(days=auto_approve_days(session))
    stale = session.scalars(select(Post).where(Post.status == PostStatus.DRAFT.value, Post.updated_at <= cutoff,
                                               Post.scheduled_at.is_not(None))).all()
    for post in stale:
        _set(post, PostStatus.APPROVED)
        session.add(AuditEntry(actor="system", action="auto_approve", target=f"post:{post.id}"))
    session.commit()
    return len(stale)

