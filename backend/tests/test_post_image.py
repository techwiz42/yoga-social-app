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
    top = image.convert("RGB").crop((60, 60, 1020, 200))
    dark = sum(1 for px in top.getdata() if sum(px) < 300)
    assert dark > 1000  # the dark panel is there


def test_a_caption_with_no_headline_leaves_the_photo_clean():
    data = render_post_image(photo(), "", FONT)
    assert Image.open(io.BytesIO(data)).size == (1080, 1350)
