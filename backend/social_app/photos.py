import base64
import io
import json
from dataclasses import dataclass

from PIL import Image, ImageOps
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
        # Phone cameras store the picture sideways and say so in the EXIF orientation. The crops are re-encoded
        # without that tag, so the picture must be turned upright first or it publishes rotated.
        image = ImageOps.exif_transpose(source).convert("RGB")
    outputs: dict[str, bytes] = {}
    for label, (ratio_w, ratio_h) in FORMATS.items():
        cropped = image.crop(center_crop_box(image.width, image.height, ratio_w, ratio_h))
        buffer = io.BytesIO()
        cropped.save(buffer, format="JPEG", quality=90)
        outputs[label] = buffer.getvalue()
    return outputs


def thumbnail_jpeg(data: bytes, width: int = 360) -> bytes:
    """The 4:5 crop that Instagram will show, at a size for the review screens."""
    crop = Image.open(io.BytesIO(render_formats(data)["4:5"]))
    crop.thumbnail((width, round(width * 5 / 4)), Image.LANCZOS)
    buffer = io.BytesIO()
    crop.convert("RGB").save(buffer, format="JPEG", quality=85)
    return buffer.getvalue()

