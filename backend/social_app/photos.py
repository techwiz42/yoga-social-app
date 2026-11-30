import base64
import io
import json
from dataclasses import dataclass

from PIL import Image
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import prompts
from .claude import Claude
from .drive import DriveClient
from .models import Media

FORMATS = {"4:5": (4, 5), "1:1": (1, 1), "9:16": (9, 16)}


def center_crop_box(width: int, height: int, ratio_w: int, ratio_h: int) -> tuple[int, int, int, int]:
    target = ratio_w / ratio_h
    if width / height > target:
        new_width = round(height * target)
        left = (width - new_width) // 2
        return left, 0, left + new_width, height
    new_height = round(width / target)
    top = (height - new_height) // 2
    return 0, top, width, top + new_height


def render_formats(data: bytes) -> dict[str, bytes]:
    """The publishable crops of one photo, as JPEG bytes, keyed by aspect ratio."""
    with Image.open(io.BytesIO(data)) as source:
        image = source.convert("RGB")
    outputs: dict[str, bytes] = {}
    for label, (ratio_w, ratio_h) in FORMATS.items():
        cropped = image.crop(center_crop_box(image.width, image.height, ratio_w, ratio_h))
        buffer = io.BytesIO()
        cropped.save(buffer, format="JPEG", quality=90)
        outputs[label] = buffer.getvalue()
    return outputs


class PhotoReview(BaseModel):
    score: float = Field(ge=0, le=10)
    people_present: bool
    notes: str = Field(max_length=300)


def _jpeg_for_model(data: bytes) -> bytes:
    with Image.open(io.BytesIO(data)) as source:
        image = source.convert("RGB")
        image.thumbnail((1024, 1024))
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=85)
    return buffer.getvalue()


def score_photo(session: Session, claude: Claude, media: Media, data: bytes) -> PhotoReview:
    version, system = prompts.load("score_photo")
    encoded = base64.b64encode(_jpeg_for_model(data)).decode("ascii")
    content = [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": encoded}},
        {"type": "text", "text": "Review this photo as described in the instructions."},
    ]
    reply = claude.complete(prompt="score_photo", prompt_version=version, system=system, content=content,
                            max_tokens=300, refs={"media_id": media.id})
    review = PhotoReview.model_validate(json.loads(reply.text))
    media.score = review.score
    if review.people_present and not media.people_present:
        media.has_release = True  # group and studio photos are used unless someone asks not to appear
    media.people_present = media.people_present or review.people_present
    media.notes = review.notes
    session.commit()
    return review


@dataclass(frozen=True)
class ScoringResult:
    scored: int
    failed: int


def score_unscored(session: Session, claude: Claude, drive: DriveClient) -> ScoringResult:
    scored = failed = 0
    for media in session.scalars(select(Media).where(Media.score.is_(None), Media.kind == "photo")).all():
        try:
            score_photo(session, claude, media, drive.download(media.drive_file_id))
            scored += 1
        except (ValueError, KeyError, json.JSONDecodeError):
            failed += 1
    return ScoringResult(scored=scored, failed=failed)


def thumbnail_jpeg(data: bytes, width: int = 360) -> bytes:
    """The 4:5 crop that Instagram will show, at a size for the review screens."""
    crop = Image.open(io.BytesIO(render_formats(data)["4:5"]))
    crop.thumbnail((width, round(width * 5 / 4)), Image.LANCZOS)
    buffer = io.BytesIO()
    crop.convert("RGB").save(buffer, format="JPEG", quality=85)
    return buffer.getvalue()


def warm_thumbnails(session_factory, drive: DriveClient) -> int:
    """Make and store the thumbnail of every photo that does not have one, so the review screens load at once.
    Runs in the background after start-up; a photo that fails is skipped and tried again next time."""
    from .models import Media

    made = 0
    with session_factory() as session:
        pending = session.scalars(select(Media.id).where(Media.thumbnail.is_(None))).all()
    for media_id in pending:
        with session_factory() as session:
            media = session.get(Media, media_id)
            if media is None or media.thumbnail is not None:
                continue
            try:
                from .media_store import thumbnail_source

                media.thumbnail = thumbnail_jpeg(thumbnail_source(media, drive.download(media.drive_file_id)))
            except Exception:
                continue
            session.commit()
            made += 1
    return made
