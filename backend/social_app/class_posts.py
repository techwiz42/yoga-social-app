import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import prompts
from .claude import Claude
from .content_safety import flag_reason, release_problem, times_in
from .models import ClassSet, Media, Post, Setting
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


def compose(session: Session, claude: Claude, class_set_id: int, media_id: int, when: datetime, now: datetime) -> Post:
    """Draft one class post for a chosen set, photo and time. The caption comes from the set's summary; it goes into
    review as a draft, or is held for a human if it breaks a rule."""
    local = when.replace(tzinfo=PACIFIC)
    if local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None) <= now:
        raise ClassPostError("that time has already passed")
    class_set = session.get(ClassSet, class_set_id)
    if class_set is None:
        raise ClassPostError("class set not found")
    media = session.get(Media, media_id)
    if media is None:
        raise ClassPostError("photo not found")
    if media.score is None and media.kind != "video":
        raise ClassPostError("that photo has not been reviewed yet")
    problem = release_problem(media.people_present, media.has_release)
    if problem:
        raise ClassPostError(f"that photo cannot be used: {problem}")

    time_text = local.strftime("%I:%M %p").lstrip("0")
    date_text = local.strftime("%A, %B %d, %Y").replace(" 0", " ")
    voice = session.get(Setting, "voice_guide")
    payload = {
        # Poses, themes and intentions are left out on purpose: the caption must not name the practice's specifics.
        "class": {"title": class_set.title, "summary": class_set.summary},
        "date": date_text, "time": time_text, "photo_notes": media.notes, "learned_style": style_notes(session),
        "voice_guide": voice.value_json if voice else "",
    }
    version, system = prompts.load("compose_class_post")
    data = None
    for attempt in range(2):
        reply = claude.complete(prompt="compose_class_post", prompt_version=version, system=system,
                                content=[{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                                max_tokens=1500, refs={"class_set_id": class_set_id, "media_id": media_id,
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
    if held is None:
        stated = times_in(caption) - {local.strftime("%H:%M")}
        if stated:
            held = f"states a time other than {time_text}: {', '.join(sorted(stated))}"
    post = Post(
        status=PostStatus.NEEDS_HUMAN.value if held else PostStatus.DRAFT.value,
        platforms=["instagram"],
        scheduled_at=local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None),
        caption=caption, hashtags=hashtags, media_ids=[media_id], flag_reason=held,
        source_refs={"batch": local.strftime("%Y-%m"), "kind": "class", "class_set_id": class_set_id,
                     "class_date": local.date().isoformat(), "post_type": "class_reminder",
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
        scheduled_at=local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None),
        caption=caption, hashtags=[t.lstrip("#").strip() for t in hashtags if t.strip()][:10],
        media_ids=[media_id], flag_reason=held,
        source_refs={"batch": SINGLE_BATCH, "kind": "single", "post_type": "single"},
    )
    session.add(post)
    session.commit()
    return post
