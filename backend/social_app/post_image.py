import io
import re

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .photos import render_formats

WIDTH, HEIGHT = 1080, 1350
MARGIN = 60
PADDING = 36
FONT_SIZE = 56
LINE_SPACING = 12
MAX_HEADLINE_CHARS = 90
PANEL = (31, 77, 61)
PANEL_OPACITY = 102  # 40% opaque, so the panel is 60% transparent
INK = (255, 255, 255)


def headline_for(caption: str) -> str:
    """The first sentence of the caption, in capitals, as the headline the studio puts on its posts."""
    first = re.split(r"(?<=[.!?])\s|\n", caption.strip(), maxsplit=1)[0]
    text = first.strip().upper()
    if len(text) > MAX_HEADLINE_CHARS:
        text = text[:MAX_HEADLINE_CHARS].rsplit(" ", 1)[0]
    return text


def _wrap(text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if font.getlength(candidate) <= width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def detect_faces(base: Image.Image) -> list[tuple[int, int, int, int]]:
    """Face boxes (x1, y1, x2, y2) in the image. Faces are never covered by the headline."""
    gray = cv2.cvtColor(np.array(base.convert("RGB")), cv2.COLOR_RGB2GRAY)
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    found = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(60, 60))
    return [(int(x), int(y), int(x + w), int(y + h)) for (x, y, w, h) in found]


def _overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> int:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return max(0, w) * max(0, h)


def choose_panel_position(base: Image.Image, panel: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """Place the headline panel at the top or the bottom, whichever covers the fewest faces and the least detail
    (edges such as flowers, architecture and clutter)."""
    gray = cv2.cvtColor(np.array(base.convert("RGB")), cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(gray, 80, 160)
    height = panel[3] - panel[1]
    faces = detect_faces(base)
    candidates = [
        (MARGIN, MARGIN, WIDTH - MARGIN, MARGIN + height),
        (MARGIN, HEIGHT - MARGIN - height, WIDTH - MARGIN, HEIGHT - MARGIN),
    ]
    best, best_cost = candidates[0], None
    for rect in candidates:
        x1, y1, x2, y2 = rect
        face_cost = sum(_overlap(rect, f) for f in faces)
        detail = float(edges[y1:y2, x1:x2].mean()) if y2 > y1 else 0.0
        cost = face_cost * 10.0 + detail
        if best_cost is None or cost < best_cost:
            best, best_cost = rect, cost
    return best


def render_post_image(photo: bytes, caption: str, font_path: str) -> bytes:
    """The 4:5 crop Instagram will show, with the caption's headline in a dark panel. The panel avoids faces and
    busy detail."""
    font = ImageFont.truetype(font_path, FONT_SIZE)
    base = Image.open(io.BytesIO(render_formats(photo)["4:5"])).convert("RGBA").resize((WIDTH, HEIGHT), Image.LANCZOS)
    headline = headline_for(caption)
    if headline:
        lines = _wrap(headline, font, WIDTH - 2 * MARGIN - 2 * PADDING)
        line_height = font.getbbox("Ay")[3] + LINE_SPACING
        panel_height = len(lines) * line_height - LINE_SPACING + 2 * PADDING
        probe = (MARGIN, MARGIN, WIDTH - MARGIN, MARGIN + panel_height)
        x1, y1, x2, y2 = choose_panel_position(base, probe)
        overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        draw.rounded_rectangle((x1, y1, x2, y2), radius=28, fill=PANEL + (PANEL_OPACITY,))
        for index, line in enumerate(lines):
            draw.text((x1 + PADDING, y1 + PADDING + index * line_height), line, font=font, fill=INK)
        base = Image.alpha_composite(base, overlay)
    buffer = io.BytesIO()
    base.convert("RGB").save(buffer, format="JPEG", quality=90)
    return buffer.getvalue()


def headline_panel(caption: str, font_path: str, frame: Image.Image) -> bytes | None:
    """A transparent 1080x1350 PNG holding only the headline panel, placed away from faces and detail in `frame`.
    None when the caption has no headline."""
    headline = headline_for(caption)
    if not headline:
        return None
    font = ImageFont.truetype(font_path, FONT_SIZE)
    lines = _wrap(headline, font, WIDTH - 2 * MARGIN - 2 * PADDING)
    line_height = font.getbbox("Ay")[3] + LINE_SPACING
    panel_height = len(lines) * line_height - LINE_SPACING + 2 * PADDING
    base = frame.convert("RGBA").resize((WIDTH, HEIGHT), Image.LANCZOS)
    x1, y1, x2, y2 = choose_panel_position(base, (MARGIN, MARGIN, WIDTH - MARGIN, MARGIN + panel_height))
    layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.rounded_rectangle((x1, y1, x2, y2), radius=28, fill=PANEL + (PANEL_OPACITY,))
    for index, line in enumerate(lines):
        draw.text((x1 + PADDING, y1 + PADDING + index * line_height), line, font=font, fill=INK)
    buffer = io.BytesIO()
    layer.save(buffer, format="PNG")
    return buffer.getvalue()
