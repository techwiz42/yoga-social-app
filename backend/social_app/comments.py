import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import job_lock
from .content_safety import flag_reason
from .models import AuditEntry, Comment, InboxItem, Post, Setting

REPLY_LIMIT_PER_HOUR = 3
LOOKBACK = timedelta(days=14)
MAX_ROUTINE_LENGTH = 300

ROUTINE_TOPICS = {
    "class_times": re.compile(r"\b(time|times|schedule|when|next class)\b", re.IGNORECASE),
    "prices": re.compile(r"\b(price|prices|cost|how much|fee|fees|drop[- ]in)\b", re.IGNORECASE),
    "booking": re.compile(r"\b(book|booking|register|sign up|reserve)\b", re.IGNORECASE),
    "directions": re.compile(r"\b(where|location|directions|parking|address)\b", re.IGNORECASE),
}
NEEDS_HUMAN_WORDS = re.compile(
    r"\b(complain|complaint|rude|refund|unsafe|hurt|pain|injur\w*|angry|terrible|awful|worst|never again|problem|"
    r"issue|cemetery|grave\w*|ghost\w*|haunt\w*|dead|death|die|funeral|doctor|medic\w*|pregnan\w*|allerg\w*|sick)\b",
    re.IGNORECASE,
)
PRAISE = re.compile(r"\b(thank you|thanks|thank|love|loved|great class|amazing|beautiful|wonderful|lovely|grateful)\b",
                    re.IGNORECASE)


@dataclass(frozen=True)
class Classification:
    category: str  # "routine", "praise", or "needs_human"
    topic: str | None
    reason: str | None


@dataclass(frozen=True)
class IncomingComment:
    platform_comment_id: str
    author: str | None
    text: str


class CommentsClient(Protocol):
    def list_comments(self, platform: str, platform_post_id: str) -> list[IncomingComment]: ...

    def reply(self, platform: str, platform_comment_id: str, text: str) -> None: ...


def _needs_human(reason: str) -> Classification:
    return Classification(category="needs_human", topic=None, reason=reason)


def classify(text: str) -> Classification:
    """Routine questions get a template reply, praise gets a thank-you, and anything else goes to the owner.
    Routine needs a question mark, so a comment that merely mentions a place or time is not answered as a question."""
    reason = flag_reason(text)
    if reason is not None:
        return _needs_human(reason)
    if NEEDS_HUMAN_WORDS.search(text):
        return _needs_human("sensitive, venue, or complaint language")
    if len(text) > MAX_ROUTINE_LENGTH:
        return _needs_human("long comment")
    topics = [topic for topic, pattern in ROUTINE_TOPICS.items() if pattern.search(text)]
    if "?" in text and len(topics) == 1:
        return Classification(category="routine", topic=topics[0], reason=None)
    if len(topics) > 1:
        return _needs_human("more than one question")
    if PRAISE.search(text) and "?" not in text:
        return Classification(category="praise", topic="thanks", reason=None)
    return _needs_human("not a routine question or praise")


def _templates(session: Session) -> dict[str, str]:
    row = session.get(Setting, "reply_templates")
    return row.value_json if row is not None else {}


def _reply_count_within(session: Session, since: datetime) -> int:
    return session.query(Comment).filter(Comment.reply_status == "posted", Comment.replied_at >= since).count()


def run_triage(session: Session, client: CommentsClient, now: datetime, *, paused: bool) -> dict[str, int]:
    """Fetch comments on recent posts, classify them, and post approved template replies within the hourly limit.
    While paused, comments are still fetched and classified, but nothing is posted."""
    owner = uuid.uuid4().hex
    if not job_lock.acquire(session, "comments", owner=owner):
        return {"skipped": 1}
    counts = {"new": 0, "to_owner": 0, "queued": 0, "replied": 0, "failed": 0}
    try:
        posts = session.scalars(select(Post).where(Post.status == "published",
                                                   Post.updated_at >= now - LOOKBACK)).all()
        templates = _templates(session)
        for post in posts:
            for platform, platform_post_id in post.platform_post_ids.items():
                for incoming in client.list_comments(platform, platform_post_id):
                    if session.query(Comment).filter_by(platform_comment_id=incoming.platform_comment_id).first():
                        continue
                    verdict = classify(incoming.text)
                    comment = Comment(platform=platform, platform_comment_id=incoming.platform_comment_id,
                                      post_id=post.id, author_handle=incoming.author, text=incoming.text,
                                      category=verdict.category, received_at=now)
                    session.add(comment)
                    session.flush()
                    counts["new"] += 1
                    if verdict.category == "needs_human":
                        session.add(InboxItem(kind="comment", source_ref=f"comment:{comment.id}",
                                              detail=f"{verdict.reason}: {incoming.text}"))
                        counts["to_owner"] += 1
                        continue
                    template = templates.get(verdict.topic)
                    if template is None or flag_reason(template) is not None:
                        comment.category = "needs_human"
                        session.add(InboxItem(kind="comment", source_ref=f"comment:{comment.id}",
                                              detail=f"no approved reply for topic '{verdict.topic}': {incoming.text}"))
                        counts["to_owner"] += 1
                        continue
                    comment.reply_text = template
                    comment.reply_status = "queued"
                    counts["queued"] += 1
        session.commit()

        if paused:
            return counts
        queued = session.scalars(select(Comment).where(Comment.reply_status == "queued")
                                 .order_by(Comment.received_at)).all()
        for comment in queued:
            if _reply_count_within(session, now - timedelta(hours=1)) >= REPLY_LIMIT_PER_HOUR:
                break
            try:
                client.reply(comment.platform, comment.platform_comment_id, comment.reply_text)
            except Exception as exc:
                comment.reply_status = "failed"
                session.add(InboxItem(kind="comment", source_ref=f"comment:{comment.id}",
                                      detail=f"automatic reply failed: {exc}"))
                counts["failed"] += 1
                session.commit()
                continue
            comment.reply_status = "posted"
            comment.replied_at = now
            session.add(AuditEntry(actor="system", action="auto_reply", target=f"comment:{comment.id}",
                                   detail_json={"topic": classify(comment.text).topic,
                                                "reply_text": comment.reply_text}))
            session.commit()
            counts["replied"] += 1
        return counts
    finally:
        job_lock.release(session, "comments", owner=owner)
