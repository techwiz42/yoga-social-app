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


