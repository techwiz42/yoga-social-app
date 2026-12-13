import io

import pytest
from PIL import Image
from sqlalchemy import select

from social_app.claude import BudgetExhausted
from social_app.models import Media
from social_app.photos import center_crop_box, render_formats
from tests.fakes import make_claude, text_reply


def jpeg(size, color=(120, 160, 90)):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="JPEG")
    return buffer.getvalue()


def add_media(session, drive_file_id="a", **kwargs):
    media = Media(drive_file_id=drive_file_id, sha256=drive_file_id * 64 if len(drive_file_id) == 1 else "0" * 64,
                  width=100, height=100, **kwargs)
    session.add(media)
    session.commit()
    return media


# ---- cropping -----------------------------------------------------------------------------------------------

def test_a_wide_photo_is_cropped_from_the_sides_to_a_tall_ratio():
    left, top, right, bottom = center_crop_box(1000, 500, 4, 5)
    assert (top, bottom) == (0, 500)
    assert round((right - left) / (bottom - top), 2) == 0.8
    assert left == (1000 - (right - left)) // 2


def test_a_tall_photo_is_cropped_from_the_top_and_bottom_to_a_wide_ratio():
    left, top, right, bottom = center_crop_box(500, 1000, 16, 9)
    assert (left, right) == (0, 500)
    assert (right - left) / (bottom - top) == pytest.approx(16 / 9, rel=0.01)


def test_every_publishing_format_has_the_right_shape():
    outputs = render_formats(jpeg((800, 600)))
    assert set(outputs) == {"4:5", "1:1", "9:16"}
    for label, (w, h) in {"4:5": (4, 5), "1:1": (1, 1), "9:16": (9, 16)}.items():
        with Image.open(io.BytesIO(outputs[label])) as img:
            assert img.width * h == pytest.approx(img.height * w, rel=0.02)


def test_the_centre_of_the_photo_stays_in_the_crop():
    image = Image.new("RGB", (900, 600), (0, 0, 0))
    image.paste((255, 0, 0), (400, 250, 500, 350))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=100)
    with Image.open(io.BytesIO(render_formats(buffer.getvalue())["1:1"])) as cropped:
        r, g, b = cropped.convert("RGB").getpixel((cropped.width // 2, cropped.height // 2))
        assert r > 200 and g < 60 and b < 60


# ---- scoring ------------------------------------------------------------------------------------------------


def test_a_phone_photo_stored_sideways_is_published_upright():
    # A landscape image whose EXIF orientation says it was taken with the phone turned: it must publish as portrait.
    image = Image.new("RGB", (200, 100), (120, 160, 90))
    exif = Image.Exif()
    exif[0x0112] = 6
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif.tobytes())
    crop = Image.open(io.BytesIO(render_formats(buffer.getvalue())["4:5"]))
    assert crop.size == (100, 125)
