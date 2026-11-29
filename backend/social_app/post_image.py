import io
import re

from PIL import Image, ImageDraw, ImageFont

from .photos import render_formats

WIDTH, HEIGHT = 1080, 1350
MARGIN = 60
PADDING = 36
FONT_SIZE = 56
LINE_SPACING = 12
MAX_HEADLINE_CHARS = 90
PANEL = (31, 77, 61)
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


def render_post_image(photo: bytes, caption: str, font_path: str) -> bytes:
    """The 4:5 crop Instagram will show, with the caption's headline in a dark panel at the top."""
    font = ImageFont.truetype(font_path, FONT_SIZE)
    base = Image.open(io.BytesIO(render_formats(photo)["4:5"])).convert("RGBA").resize((WIDTH, HEIGHT), Image.LANCZOS)
    headline = headline_for(caption)
    if headline:
        lines = _wrap(headline, font, WIDTH - 2 * MARGIN - 2 * PADDING)
        line_height = font.getbbox("Ay")[3] + LINE_SPACING
        panel_height = len(lines) * line_height - LINE_SPACING + 2 * PADDING
        overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        draw.rounded_rectangle((MARGIN, MARGIN, WIDTH - MARGIN, MARGIN + panel_height), radius=28,
                               fill=PANEL + (235,))
        for index, line in enumerate(lines):
            draw.text((MARGIN + PADDING, MARGIN + PADDING + index * line_height), line, font=font, fill=INK)
        base = Image.alpha_composite(base, overlay)
    buffer = io.BytesIO()
    base.convert("RGB").save(buffer, format="JPEG", quality=90)
    return buffer.getvalue()
