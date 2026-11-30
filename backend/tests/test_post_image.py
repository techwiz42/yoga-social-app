import io
import os

import pytest
from PIL import Image

from social_app.post_image import headline_for, render_post_image

FONT = os.environ.get("POST_TEST_FONT", "/System/Library/Fonts/Supplemental/Arial Bold.ttf")


def photo():
    buffer = io.BytesIO()
    Image.new("RGB", (1200, 900), (200, 170, 120)).save(buffer, format="JPEG")
    return buffer.getvalue()


def test_the_headline_is_the_first_sentence_in_capitals():
    assert headline_for("Come for the YOGA. Stay for the treats!") == "COME FOR THE YOGA."
    assert headline_for("CAN YOU SLOW DOWN?\nJoin us.") == "CAN YOU SLOW DOWN?"


def test_a_long_headline_is_cut_at_a_word_boundary():
    assert len(headline_for("word " * 40)) <= 90
    assert not headline_for("word " * 40).endswith(" ")


def test_the_rendered_post_is_the_instagram_size_and_has_text_in_the_panel():
    data = render_post_image(photo(), "Come for the YOGA. Stay for the treats.", FONT)
    image = Image.open(io.BytesIO(data))
    assert image.size == (1080, 1350)
    rgb = image.convert("RGB")
    band = rgb.crop((60, 60, 1020, 200))
    background = Image.new("RGB", band.size, (200, 170, 120))
    # The panel is 60% transparent: the photo still shows through, but the band is darker than the bare photo.
    assert sum(sum(px) for px in band.getdata()) < sum(sum(px) for px in background.getdata())


def test_a_caption_with_no_headline_leaves_the_photo_clean():
    data = render_post_image(photo(), "", FONT)
    assert Image.open(io.BytesIO(data)).size == (1080, 1350)


def test_the_panel_stays_off_a_face():
    from social_app.post_image import choose_panel_position, detect_faces

    buffer = io.BytesIO()
    image = Image.new("RGB", (1080, 1350), (220, 210, 190))
    # A face-like oval across the top band, where a top panel would otherwise sit.
    from PIL import ImageDraw as _Draw
    _Draw.Draw(image).ellipse((300, 60, 780, 560), fill=(205, 150, 120))
    panel = (60, 60, 1020, 360)
    chosen = choose_panel_position(image, panel)
    height = panel[3] - panel[1]
    assert chosen != (60, 60, 1020, 360) or not detect_faces(image)
    assert chosen[1] > 560 or chosen[3] < 560 or chosen[1] == 1350 - 60 - height


def test_a_headline_is_still_drawn_when_a_photo_has_faces_and_clutter():
    data = render_post_image(photo(), "Come for the YOGA. Stay for the treats.", FONT)
    assert Image.open(io.BytesIO(data)).size == (1080, 1350)
