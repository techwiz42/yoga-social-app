import json
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import job_lock, prompts
from .claude import Claude
from .content_safety import flag_reason, times_in, unsupported_times
from .models import AuditEntry, ClassRecord, Media, Post, Setting
from .style_learning import style_notes, styled_photos

PACIFIC = ZoneInfo("America/Los_Angeles")
MAX_EXAMPLES = 20


class DraftPost(BaseModel):
    platforms: list[Literal["instagram"]] = Field(min_length=1)
    scheduled_at: datetime
    media_ids: list[int] = Field(min_length=1)
    caption: str = Field(min_length=1, max_length=2200)
    hashtags: list[str] = Field(max_length=10)
    class_date: date | None = None
    post_type: str


class DraftBatch(BaseModel):
    posts: list[DraftPost]


class DraftRejected(Exception):
    """The model's output did not pass validation, so no posts from this batch were saved."""


class MissingSetting(Exception):
    pass


@dataclass(frozen=True)
class DraftOutcome:
    batch: str
    created: int
    flagged: int
    already_drafted: bool


def month_key(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


def next_month(today: date) -> tuple[int, int]:
    return (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)


def _optional_setting(session: Session, key: str, default):
    row = session.get(Setting, key)
    return default if row is None else row.value_json


def _setting(session: Session, key: str):
    row = session.get(Setting, key)
    if row is None:
        raise MissingSetting(f"setting {key!r} is not set")
    return row.value_json


def _month_bounds(year: int, month: int) -> tuple[str, str]:
    start = date(year, month, 1)
    end = date(*next_month(start), 1)
    return start.isoformat(), end.isoformat()


def _payload(session: Session, year: int, month: int) -> dict:
    start, end = _month_bounds(year, month)
    classes = session.scalars(
        select(ClassRecord).where(ClassRecord.date >= start, ClassRecord.date < end).order_by(ClassRecord.date)).all()
    media = session.scalars(select(Media).where(Media.score.is_not(None), Media.hidden.is_(False))
                            .order_by(Media.score.desc())).all()
    eligible = [m for m in media if (not m.people_present) or m.has_release]
    eligible = styled_photos(eligible)
    return {
        "month": month_key(year, month),
        "classes": [
            {"date": c.date, "time": c.time, "theme": c.theme, "poses": c.poses} for c in classes
        ],
        "media": [{"id": m.id, "score": m.score, "style_fit": m.style_fit, "notes": m.notes} for m in eligible],
        "voice_guide": _setting(session, "voice_guide"),
        "approved_examples": _optional_setting(session, "approved_examples", [])[:MAX_EXAMPLES],
        "learned_style": style_notes(session),
    }, {m.id for m in eligible}, {c.date for c in classes}


def _parse_reply(text: str) -> DraftBatch:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise DraftRejected("the model reply contained no JSON object")
    try:
        return DraftBatch.model_validate(json.loads(text[start:end + 1]))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise DraftRejected(f"the model reply did not match the expected shape: {exc}") from exc


def _check(batch: DraftBatch, eligible_media: set[int], month: str) -> list[str]:
    problems = []
    for index, post in enumerate(batch.posts, start=1):
        if post.scheduled_at.tzinfo is None:
            problems.append(f"post {index}: scheduled_at has no timezone")
            continue
        local = post.scheduled_at.astimezone(PACIFIC)
        if local.strftime("%Y-%m") != month:
            problems.append(f"post {index}: scheduled outside {month}")
        unknown = set(post.media_ids) - eligible_media
        if unknown:
            problems.append(f"post {index}: media {sorted(unknown)} is not an eligible photo")
    return problems


def draft_month(session: Session, claude: Claude, year: int, month: int) -> DraftOutcome:
    key = month_key(year, month)
    if session.scalar(select(Post.id).where(Post.source_refs["batch"].as_string() == key).limit(1)) is not None:
        return DraftOutcome(batch=key, created=0, flagged=0, already_drafted=True)

    owner = uuid.uuid4().hex
    if not job_lock.acquire(session, "drafting", owner=owner):
        raise RuntimeError("a drafting run is already in progress")
    try:
        payload, eligible, class_dates = _payload(session, year, month)
        version, system = prompts.load("draft_month")
        reply = claude.complete(
            prompt="draft_month", prompt_version=version, system=system,
            content=[{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
            max_tokens=4000, refs={"batch": key, "class_dates": sorted(class_dates), "media_ids": sorted(eligible)},
        )
        batch = _parse_reply(reply.text)
        problems = _check(batch, eligible, key)
        if problems:
            raise DraftRejected("; ".join(problems))

        times_by_date: dict[str, set[str]] = {}
        all_times: set[str] = set()
        for c in session.scalars(select(ClassRecord)).all():
            if c.time is None:
                continue
            times_by_date.setdefault(c.date, set()).add(c.time)
            all_times.add(c.time)

        flagged = 0
        for item in batch.posts:
            try:
                reason = flag_reason(item.caption)
                if reason is None:
                    allowed = times_by_date.get(item.class_date.isoformat(), set()) if item.class_date else all_times
                    unknown = unsupported_times(item.caption, allowed)
                    if unknown:
                        reason = f"states a time not in the class record: {', '.join(unknown)}"
            except Exception as exc:
                reason = f"safety check could not run: {exc}"
            status = "needs_human" if reason else "draft"
            flagged += bool(reason)
            session.add(Post(
                status=status,
                platforms=list(item.platforms),
                scheduled_at=item.scheduled_at.astimezone(ZoneInfo("UTC")).replace(tzinfo=None),
                caption=item.caption,
                hashtags=list(item.hashtags),
                media_ids=list(item.media_ids),
                flag_reason=reason,
                source_refs={"batch": key, "prompt_version": version, "post_type": item.post_type,
                             "class_date": item.class_date.isoformat() if item.class_date else None},
            ))
        session.add(AuditEntry(actor="system", action="draft_batch", target=f"month:{key}",
                               detail_json={"created": len(batch.posts), "flagged": flagged,
                                            "prompt_version": version}))
        session.commit()
        return DraftOutcome(batch=key, created=len(batch.posts), flagged=flagged, already_drafted=False)
    finally:
        job_lock.release(session, "drafting", owner=owner)
