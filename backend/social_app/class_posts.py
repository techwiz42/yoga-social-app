import json
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import prompts
from .claude import Claude
from .content_safety import flag_reason, release_problem, times_in
from .models import AuditEntry, ClassSet, Media, Post, Setting
from .posts import PostStatus
from .style_learning import style_notes

PACIFIC = ZoneInfo("America/Los_Angeles")
REGULAR_DAYS = (2, 5)  # Wednesday and Saturday; the schedule is a default, not a rule (she substitutes)


class ClassPostError(Exception):
    pass


def suggested_dates(today: date, count: int = 4) -> list[date]:
    """The next regular teaching days. Substitutions are entered by hand on any date."""
    found: list[date] = []
    day = today
    while len(found) < count:
        if day.weekday() in REGULAR_DAYS:
            found.append(day)
        day += timedelta(days=1)
    return found


def _json_object(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ClassPostError("the model reply contained no JSON object")
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise ClassPostError(f"the model reply was not valid JSON: {exc}") from exc


def _pacific_month(now: datetime) -> str:
    return now.replace(tzinfo=ZoneInfo("UTC")).astimezone(PACIFIC).strftime("%Y-%m")


def compose(session: Session, claude: Claude, class_set_ids: list[int], media_id: int, when: datetime | None,
            now: datetime) -> Post:
    """Draft one class post for a chosen set, photo and time. The caption comes from the set's summary; it goes into
    review as a draft, or is held for a human if it breaks a rule."""
    local = when.replace(tzinfo=PACIFIC) if when is not None else None
    if local is not None and local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None) <= now:
        raise ClassPostError("that time has already passed")
    class_sets = [session.get(ClassSet, set_id) for set_id in dict.fromkeys(class_set_ids)]
    if not class_sets or any(row is None for row in class_sets):
        raise ClassPostError("class set not found")
    media = session.get(Media, media_id)
    if media is None:
        raise ClassPostError("photo not found")
    if media.score is None and media.kind != "video":
        raise ClassPostError("that photo has not been reviewed yet")
    problem = release_problem(media.people_present, media.has_release)
    if problem:
        raise ClassPostError(f"that photo cannot be used: {problem}")

    time_text = local.strftime("%I:%M %p").lstrip("0") if local else ""
    date_text = local.strftime("%A, %B %d, %Y").replace(" 0", " ") if local else ""
    voice = session.get(Setting, "voice_guide")
    payload = {
        # Poses, themes and intentions are left out on purpose: the caption must not name the practice's specifics.
        "classes": [{"title": row.title, "summary": row.summary} for row in class_sets],
        "photo_notes": media.notes, "learned_style": style_notes(session),
        "voice_guide": voice.value_json if voice else "",
    }
    if local is not None:
        payload["date"], payload["time"] = date_text, time_text  # no event date or time goes on the post unless given
    version, system = prompts.load("compose_class_post")
    data = None
    for attempt in range(2):
        reply = claude.complete(prompt="compose_class_post", prompt_version=version, system=system,
                                content=[{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                                max_tokens=1500, refs={"class_set_ids": list(class_set_ids), "media_id": media_id,
                                                       "attempt": attempt + 1})
        try:
            data = _json_object(reply.text)
            break
        except ClassPostError:
            if attempt == 1:
                raise

    caption = str(data.get("caption", "")).strip()
    hashtags = [str(t).lstrip("#").strip() for t in data.get("hashtags", []) if str(t).strip()][:8]
    if not caption:
        raise ClassPostError("the caption came back empty")

    held = flag_reason(caption)
    if held is None and local is not None:
        stated = times_in(caption) - {local.strftime("%H:%M")}
        if stated:
            held = f"states a time other than {time_text}: {', '.join(sorted(stated))}"
    post = Post(
        status=PostStatus.NEEDS_HUMAN.value if held else PostStatus.DRAFT.value,
        platforms=["instagram"],
        scheduled_at=None,  # the publish date is set on review; the class date is kept in source_refs
        caption=caption, hashtags=hashtags, media_ids=[media_id], flag_reason=held,
        source_refs={"batch": local.strftime("%Y-%m") if local else _pacific_month(now), "kind": "class",
                     "class_set_ids": list(dict.fromkeys(class_set_ids)),
                     "class_date": local.date().isoformat() if local else None, "post_type": "class_reminder",
                     "prompt_version": version},
    )
    session.add(post)
    session.commit()
    return post


SINGLE_BATCH = "single"


def compose_single(session: Session, media_id: int, caption: str, hashtags: list[str], when: datetime,
                   now: datetime) -> Post:
    """A post that is not tied to a class: one photo or video, the studio's own caption, and a time. It goes into
    review as a draft, or is held for a human if it breaks a rule. It never counts toward a month's drafts."""
    local = when.replace(tzinfo=PACIFIC)
    if local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None) <= now:
        raise ClassPostError("that time has already passed")
    caption = caption.strip()
    if not caption:
        raise ClassPostError("the caption is empty")
    media = session.get(Media, media_id)
    if media is None:
        raise ClassPostError("photo not found")
    if media.kind == "photo" and media.score is None:
        raise ClassPostError("that photo has not been reviewed yet")
    problem = release_problem(media.people_present, media.has_release)
    if problem:
        raise ClassPostError(f"that photo cannot be used: {problem}")
    held = flag_reason(caption)
    post = Post(
        status=PostStatus.NEEDS_HUMAN.value if held else PostStatus.DRAFT.value,
        platforms=["instagram"],
        scheduled_at=None,  # the publish date is set on review; the class date is kept in source_refs
        caption=caption, hashtags=[t.lstrip("#").strip() for t in hashtags if t.strip()][:10],
        media_ids=[media_id], flag_reason=held,
        source_refs={"batch": SINGLE_BATCH, "kind": "single", "post_type": "single"},
    )
    session.add(post)
    session.commit()
    return post


def set_publish_date(session: Session, post: Post, publish_at: datetime, actor: str) -> None:
    """The date the post goes out. It is separate from the date of the class it advertises."""
    from .review import ReviewError

    if post.status not in ("draft", "approved", "needs_human"):
        raise ReviewError(f"a {post.status} post's publish date cannot be changed")
    post.scheduled_at = publish_at.replace(tzinfo=ZoneInfo("America/Los_Angeles")).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
    session.add(AuditEntry(actor=actor, action="set_publish_date", target=f"post:{post.id}"))
    session.commit()


URL_PATTERN = re.compile(r"https?://[^\s)\]>\"']+")


def compose_from_text(session: Session, claude: Claude, text: str, media_id: int, when: datetime | None,
                      now: datetime) -> Post:
    """Draft a post from the studio's own words, with no class set. A web address in the words is kept exactly as typed."""
    local = when.replace(tzinfo=PACIFIC) if when is not None else None
    if local is not None and local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None) <= now:
        raise ClassPostError("that time has already passed")
    text = text.strip()
    if not text:
        raise ClassPostError("describe the post first")
    media = session.get(Media, media_id)
    if media is None:
        raise ClassPostError("photo not found")
    if media.score is None and media.kind != "video":
        raise ClassPostError("that photo has not been reviewed yet")
    problem = release_problem(media.people_present, media.has_release)
    if problem:
        raise ClassPostError(f"that photo cannot be used: {problem}")

    time_text = local.strftime("%I:%M %p").lstrip("0") if local else ""
    date_text = local.strftime("%A, %B %d, %Y").replace(" 0", " ") if local else ""
    payload = {"description": text, "photo_notes": media.notes,
               "learned_style": style_notes(session), "voice_guide": _voice_guide(session)}
    if local is not None:
        payload["date"], payload["time"] = date_text, time_text
    version, system = prompts.load("compose_text_post")
    reply = claude.complete(prompt="compose_text_post", prompt_version=version, system=system,
                            content=[{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                            max_tokens=1500, refs={"media_id": media_id, "kind": "text"})
    data = _json_object(reply.text)
    caption = str(data.get("caption", "")).strip()
    hashtags = [str(t).lstrip("#").strip() for t in data.get("hashtags", []) if str(t).strip()][:8]
    if not caption:
        raise ClassPostError("the caption came back empty")
    for url in URL_PATTERN.findall(text):
        if url not in caption:
            caption = f"{caption}\n{url}"

    held = flag_reason(caption)
    if held is None and local is not None:
        stated = times_in(caption) - {local.strftime("%H:%M")}
        if stated:
            held = f"states a time other than {time_text}: {', '.join(sorted(stated))}"
    post = Post(
        status=PostStatus.NEEDS_HUMAN.value if held else PostStatus.DRAFT.value,
        platforms=["instagram"],
        scheduled_at=None,
        caption=caption, hashtags=hashtags, media_ids=[media_id], flag_reason=held,
        source_refs={"batch": local.strftime("%Y-%m") if local else _pacific_month(now), "kind": "text",
                     "class_set_ids": [], "class_date": local.date().isoformat() if local else None,
                     "post_type": "announcement", "prompt_version": version},
    )
    session.add(post)
    session.commit()
    return post


def _voice_guide(session: Session) -> str:
    row = session.get(Setting, "voice_guide")
    return row.value_json if row else ""
