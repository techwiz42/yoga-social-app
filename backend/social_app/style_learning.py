import json
from datetime import datetime

import httpx
from sqlalchemy.orm import Session

from . import prompts
from .claude import Claude
from .models import Setting
from .together import TogetherError, image_part

STYLE_SETTING = "learned_style"
MAX_IMAGES = 12
MAX_EXAMPLES = 20


def _json_object(text: str, fallback_key: str) -> dict:
    """The model's description. If it answers in prose instead of JSON, the prose is kept as the description."""
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            pass
    return {fallback_key: text.strip()}


def learn_style(session: Session, http: httpx.Client, claude: Claude, together, posts: list[dict],
                now: datetime) -> dict:
    """Learn the studio's voice from its captions (Claude) and its look from its photos (TogetherAI). The result is
    stored as style notes for drafting; the owner's own voice guide is not changed."""
    captioned = [p for p in posts if p.get("caption")]
    voice = {"voice": "", "favourite_phrases": []}
    if captioned:
        version, system = prompts.load("learn_tone")
        text = "\n\n---\n\n".join(p["caption"] for p in captioned[:40])
        reply = claude.complete(prompt="learn_tone", prompt_version=version, system=system,
                                content=[{"type": "text", "text": text}], max_tokens=800,
                                refs={"captions": min(len(captioned), 40)})
        voice = {"voice": "", "favourite_phrases": [], **_json_object(reply.text, "voice")}

    images: list[tuple[bytes, str]] = []
    for post in posts:
        if len(images) >= MAX_IMAGES:
            break
        url = post.get("media_url")
        if post.get("media_type") not in ("IMAGE", "CAROUSEL_ALBUM") or not url:
            continue
        response = http.get(url)
        if response.status_code == 200:
            images.append((response.content, response.headers.get("content-type", "image/jpeg").split(";")[0]))
    look = {"style": "", "typography": "", "prefers": [], "avoids": []}
    if images:
        version, system = prompts.load("learn_images")
        content = [{"type": "text", "text": f"{len(images)} photo(s), in order."}]
        content += [image_part(data, mime) for data, mime in images]
        try:
            reply = together.complete(prompt="learn_images", prompt_version=version, system=system, content=content,
                                      max_tokens=4000, refs={"images": len(images)})
            look = {"style": "", "typography": "", "prefers": [], "avoids": [], **_json_object(reply.text, "style")}
        except TogetherError:
            images = []

    learned = {"voice": voice.get("voice", ""), "favourite_phrases": voice.get("favourite_phrases", []),
               "look": look.get("style", ""), "typography": look.get("typography", ""),
               "prefers": look.get("prefers", []), "avoids": look.get("avoids", []),
               "examples": [p["caption"] for p in captioned[:MAX_EXAMPLES]], "learned_at": now.isoformat(),
               "posts_read": len(posts), "photos_read": len(images)}
    row = session.get(Setting, STYLE_SETTING)
    if row is None:
        session.add(Setting(key=STYLE_SETTING, value_json=learned))
    else:
        row.value_json = learned
    session.commit()
    return learned


def style_notes(session: Session) -> str:
    """The learned style as plain text for drafting and photo choice; empty until the studio's posts have been read."""
    row = session.get(Setting, STYLE_SETTING)
    if row is None:
        return ""
    value = row.value_json
    parts = [value.get("voice", ""), value.get("look", "")]
    if value.get("typography"):
        parts.append("Typography on the studio's graphics: " + value["typography"])
    if value.get("favourite_phrases"):
        parts.append("Phrases the studio uses: " + ", ".join(value["favourite_phrases"]))
    if value.get("prefers"):
        parts.append("Photos the studio prefers: " + ", ".join(value["prefers"]))
    if value.get("avoids"):
        parts.append("Photos to avoid: " + ", ".join(value["avoids"]))
    return "\n".join(p for p in parts if p)


STYLE_FIT_THRESHOLD = 5.0


def _style_fit_reply(text: str) -> tuple[float, str]:
    data = _json_object(text, "reason")
    score = float(data.get("score", 0))
    return max(0.0, min(10.0, score)), str(data.get("reason", "")).strip()


def score_style_fit(session: Session, together, media, data: bytes, style: str) -> None:
    """How closely one photo matches the learned look. Stored on the photo for drafting."""
    from .photos import _jpeg_for_model

    version, system = prompts.load("score_style")
    content = [{"type": "text", "text": f"The studio's learned style notes:\n{style}"},
               image_part(_jpeg_for_model(data), "image/jpeg")]
    reply = together.complete(prompt="score_style", prompt_version=version, system=system, content=content,
                              max_tokens=300, refs={"media_id": media.id})
    media.style_fit, media.style_note = _style_fit_reply(reply.text)
    session.commit()


def score_styles(session: Session, together, drive, style: str | None = None) -> dict:
    """Score every photo that drafting may use against the learned look. Run after the look is learned."""
    from sqlalchemy import select

    from .models import Media

    style = style if style is not None else style_notes(session)
    if not style:
        return {"scored": 0, "failed": 0, "reason": "no learned style yet"}
    scored = failed = 0
    for media in session.scalars(select(Media).where(Media.score.is_not(None), Media.kind == "photo")).all():
        if media.people_present and not media.has_release:
            continue
        try:
            score_style_fit(session, together, media, drive.download(media.drive_file_id), style)
            scored += 1
        except (TogetherError, ValueError, KeyError, json.JSONDecodeError):
            failed += 1
    return {"scored": scored, "failed": failed}


MIN_DRAFT_PHOTOS = 8


def styled_photos(eligible: list, threshold: float = STYLE_FIT_THRESHOLD, minimum: int = MIN_DRAFT_PHOTOS) -> list:
    """Photos for drafting, best fit first. Photos below the threshold are dropped, but at least `minimum` of the
    best-fitting photos are always kept, so a sparse library still gives drafting a real choice. Photos not yet
    scored (for example, added since the look was last learned) are kept after the scored ones."""
    scored = sorted((m for m in eligible if m.style_fit is not None),
                    key=lambda m: (m.style_fit, m.score or 0), reverse=True)
    fitting = [m for m in scored if m.style_fit >= threshold]
    if len(fitting) < minimum:
        fitting = scored[:minimum]
    unscored = [m for m in eligible if m.style_fit is None]
    return fitting + unscored
