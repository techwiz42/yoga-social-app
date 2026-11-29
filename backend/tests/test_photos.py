import io

import pytest
from PIL import Image
from sqlalchemy import select

from social_app.claude import BudgetExhausted
from social_app.models import Media
from social_app.photos import center_crop_box, render_formats, score_photo, score_unscored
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

def test_a_review_updates_the_media_record(session, session_factory):
    media = add_media(session, "a")
    claude, api = make_claude(session_factory, [text_reply('{"score": 8, "people_present": true, "notes": "Calm lawn scene."}')])
    score_photo(session, claude, media, jpeg((50, 50)))
    session.refresh(media)
    assert (media.score, media.people_present, media.notes) == (8, True, "Calm lawn scene.")
    image_block = api.calls[0]["messages"][0]["content"][0]
    assert image_block["type"] == "image" and image_block["source"]["media_type"] == "image/jpeg"


def test_people_present_is_never_cleared_by_a_later_review(session, session_factory):
    media = add_media(session, "a", people_present=True)
    claude, _ = make_claude(session_factory, [text_reply('{"score": 6, "people_present": false, "notes": "Mat only."}')])
    score_photo(session, claude, media, jpeg((50, 50)))
    session.refresh(media)
    assert media.people_present is True


def test_a_malformed_review_leaves_the_photo_unscored(session, session_factory):
    media = add_media(session, "a")
    claude, _ = make_claude(session_factory, [text_reply("I think it is nice")])
    with pytest.raises(ValueError):
        score_photo(session, claude, media, jpeg((50, 50)))
    session.refresh(media)
    assert media.score is None


def test_a_score_outside_the_range_is_rejected(session, session_factory):
    media = add_media(session, "a")
    claude, _ = make_claude(session_factory, [text_reply('{"score": 14, "people_present": false, "notes": "x"}')])
    with pytest.raises(ValueError):
        score_photo(session, claude, media, jpeg((50, 50)))


class DriveStub:
    def __init__(self, contents):
        self.contents = contents

    def list_files(self, folder_id):
        return []

    def download(self, file_id):
        return self.contents[file_id]


def test_unscored_photos_are_scored_and_failures_are_counted(session, session_factory):
    add_media(session, "a")
    add_media(session, "b")
    drive = DriveStub({"a": jpeg((50, 50)), "b": jpeg((50, 50))})
    claude, _ = make_claude(session_factory, [
        text_reply('{"score": 7, "people_present": false, "notes": "ok"}'),
        text_reply("not json"),
    ])
    result = score_unscored(session, claude, drive)
    assert (result.scored, result.failed) == (1, 1)
    assert session.scalar(select(Media.score).where(Media.drive_file_id == "a")) == 7


def test_an_exhausted_budget_stops_scoring_rather_than_skipping_photos(session, session_factory):
    add_media(session, "a")
    drive = DriveStub({"a": jpeg((50, 50))})
    claude, _ = make_claude(session_factory, [BudgetExhausted("used up")])
    with pytest.raises(BudgetExhausted):
        score_unscored(session, claude, drive)
