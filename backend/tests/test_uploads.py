import io
import subprocess
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from social_app import auth
from social_app.api import AppDeps, Jobs, create_app
from social_app.db import utcnow
from social_app.media_store import MediaFiles, UploadError, save_upload
from social_app.models import Media, Post
from social_app.publishing import run_publishing
from social_app.signed_urls import make_video_url_for, sign_video, verify_video
from tests.test_api import IMAGE_SECRET, INSTRUCTOR, INSTRUCTOR_PASSWORD, NOW, OWNER, OWNER_PASSWORD, basic
from tests.test_api import SESSION_SECRET
from tests.test_publishing import FakePublisher

SECRET_KEY = "k" * 40


def make_video(path, seconds):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size=320x240:rate=10:duration={seconds}",
                    "-pix_fmt", "yuv420p", str(path)], check=True, capture_output=True, timeout=120)
    return path.read_bytes()


def photo_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (800, 600), (120, 160, 110)).save(buffer, format="JPEG")
    return buffer.getvalue()


@pytest.fixture
def client(session_factory, tmp_path):
    class Drive:
        def download(self, file_id):
            raise AssertionError("uploads must not come from Drive")

        def list_files(self, folder_id):
            return []

    upload_dir = str(tmp_path / "uploads")
    deps = AppDeps(session_factory=session_factory, accounts=auth.Accounts(
        OWNER, auth.hash_password(OWNER_PASSWORD), INSTRUCTOR, auth.hash_password(INSTRUCTOR_PASSWORD)),
        codec=auth.SessionCodec(SESSION_SECRET), drive=MediaFiles(Drive(), upload_dir), image_url_secret=IMAGE_SECRET,
        jobs=Jobs(draft=None, publish=None, comments=None), upload_dir=upload_dir, clock=lambda: NOW)
    test_client = TestClient(create_app(deps))
    test_client.headers.update(basic(INSTRUCTOR))
    return test_client


def test_a_photo_is_uploaded_and_read_back(client, session_factory, tmp_path):
    response = client.post("/api/media/upload", files={"file": ("sunrise.jpg", photo_bytes(), "image/jpeg")})
    assert response.status_code == 200 and response.json()["kind"] == "photo"
    with session_factory() as session:
        media = session.get(Media, response.json()["id"])
        assert media.drive_file_id.startswith("upload:")
        assert MediaFiles(None, str(tmp_path / "uploads")).download(media.drive_file_id) == photo_bytes()


def test_a_video_of_sixty_seconds_or_less_is_accepted(client, tmp_path):
    clip = make_video(tmp_path / "short.mp4", 3)
    response = client.post("/api/media/upload", files={"file": ("short.mp4", clip, "video/mp4")})
    assert response.status_code == 200 and response.json()["kind"] == "video"


def test_a_video_longer_than_sixty_seconds_is_trimmed_to_sixty(client, session_factory, tmp_path):
    from social_app.media_store import video_size

    clip = make_video(tmp_path / "long.mp4", 65)
    response = client.post("/api/media/upload", files={"file": ("long.mp4", clip, "video/mp4")})
    assert response.status_code == 200
    with session_factory() as session:
        media = session.get(Media, response.json()["id"])
    stored = tmp_path / "uploads" / media.drive_file_id[len("upload:"):]
    duration, width, height = video_size(stored)
    assert 59.5 <= duration <= 60.5


def test_a_video_post_carries_its_headline_across_the_whole_clip(session, tmp_path):
    from social_app.media_store import post_video_bytes, video_size

    clip = make_video(tmp_path / "clip.mp4", 3)
    folder = tmp_path / "uploads"
    folder.mkdir()
    (folder / "clip.mp4").write_bytes(clip)
    media = Media(id=71, drive_file_id="upload:clip.mp4", sha256="e" * 64, width=320, height=240,
                  kind="video", people_present=True, has_release=True)
    font = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
    data = post_video_bytes(media, "Come as you are.", str(folder), font)
    out = folder / "rendered-check.mp4"
    out.write_bytes(data)
    duration, width, height = video_size(out)
    assert (width, height) == (1080, 1350)
    assert 2.5 <= duration <= 3.5


def test_other_file_types_are_refused(client):
    response = client.post("/api/media/upload", files={"file": ("notes.gif", b"GIF89a", "image/gif")})
    assert response.status_code == 400


def test_a_video_post_is_published_as_a_video_with_a_signed_link(session, tmp_path):
    clip = make_video(tmp_path / "clip.mp4", 3)
    folder = tmp_path / "uploads"
    folder.mkdir()
    (folder / "clip.mp4").write_bytes(clip)
    session.add(Media(id=70, drive_file_id="upload:clip.mp4", sha256="d" * 64, width=320, height=240,
                      kind="video", people_present=True, has_release=True))
    session.add(Post(status="approved", platforms=["instagram"], caption="Come as you are.", hashtags=[],
                     media_ids=[70], scheduled_at=utcnow() - timedelta(minutes=5)))
    session.commit()
    publisher = FakePublisher()
    video_url_for = make_video_url_for("https://media.test", b"s" * 32, utcnow)
    run_publishing(session, publisher, lambda post: "unused", utcnow(), dry_run=False, video_url_for=video_url_for)
    _, _, url, media_type = publisher.calls[0]
    assert media_type == "REELS" and url.startswith("https://media.test/videos/")


def test_a_signed_video_link_works_only_for_its_post_and_until_it_expires():
    url = sign_video("https://media.test", b"s" * 32, 70, NOW)
    expires = int(url.split("exp=")[1].split("&")[0])
    sig = url.split("sig=")[1]
    assert verify_video(b"s" * 32, 70, expires, sig, NOW)
    assert not verify_video(b"s" * 32, 71, expires, sig, NOW)
    assert not verify_video(b"s" * 32, 70, expires, sig, NOW + timedelta(hours=2))


def test_an_uploaded_video_can_be_chosen_for_a_post_without_a_score(session):
    from social_app.review import swap_media

    session.add(Media(id=80, drive_file_id="upload:v.mp4", sha256="f" * 64, width=1080, height=1350,
                      kind="video", score=None, people_present=True, has_release=True))
    post = Post(status="draft", platforms=["instagram"], caption="Hi.", hashtags=[], media_ids=[1])
    session.add(post)
    session.commit()
    swap_media(session, post, [80], "owner@example.com")
    assert post.media_ids == [80]


def test_a_removed_photo_leaves_the_library_and_an_upload_file_is_deleted(client, session_factory, tmp_path):
    response = client.post("/api/media/upload", files={"file": ("gone.jpg", photo_bytes(), "image/jpeg")})
    media_id = response.json()["id"]
    removed = client.delete(f"/api/media/{media_id}")
    assert removed.status_code == 200
    assert all(m["id"] != media_id for m in client.get("/api/media").json())
    with session_factory() as session:
        media = session.get(Media, media_id)
        assert media.hidden is True
    assert not any((tmp_path / "uploads").glob("*.jpg"))


def test_a_draft_without_a_publish_date_cannot_be_approved(session):
    from datetime import datetime as _datetime

    from social_app.models import Post as _Post
    from social_app.review import ReviewError, approve

    post = _Post(status="draft", platforms=["instagram"], caption="Soon.", hashtags=[], media_ids=[1])
    session.add(post)
    session.commit()
    with pytest.raises(ReviewError):
        approve(session, post, "owner")
    post.scheduled_at = _datetime(2026, 12, 5, 17, 0)
    approve(session, post, "owner")
    assert post.status == "approved"


def test_delete_waiting_removes_drafts_for_the_month_and_leaves_approved_posts(session):
    from social_app.models import Post as _Post
    from social_app.review import delete_post, delete_waiting

    session.add_all([
        _Post(status="draft", platforms=["instagram"], caption="a", hashtags=[], media_ids=[1],
              source_refs={"batch": "2026-12"}),
        _Post(status="approved", platforms=["instagram"], caption="b", hashtags=[], media_ids=[1],
              source_refs={"batch": "2026-12"}),
    ])
    session.commit()
    assert delete_waiting(session, "2026-12", "owner") == 1
    rows = {p.caption: p for p in session.query(_Post).all()}
    assert rows["a"].hidden is True and rows["a"].status == "skipped"
    assert rows["b"].hidden is False and rows["b"].status == "approved"
    scheduled = _Post(status="scheduled", platforms=["instagram"], caption="c", hashtags=[], media_ids=[1],
                      source_refs={"batch": "2026-12"})
    session.add(scheduled)
    session.commit()
    from social_app.review import ReviewError
    with pytest.raises(ReviewError):
        delete_post(session, scheduled, "owner")


def test_uploading_a_removed_file_again_brings_it_back_into_the_library(session, tmp_path):
    from social_app.media_store import save_upload

    data = photo_bytes()
    first = save_upload(session, str(tmp_path / "uploads"), "back.jpg", data, NOW)
    first.hidden = True
    session.commit()
    again = save_upload(session, str(tmp_path / "uploads"), "back.jpg", data, NOW)
    assert again.id == first.id and again.hidden is False


def test_a_still_photo_becomes_a_short_silent_reel_with_its_headline(tmp_path):
    from social_app.media_store import render_still_reel, video_size

    out = tmp_path / "reel.mp4"
    render_still_reel(photo_bytes(), "Come as you are.", "/System/Library/Fonts/Supplemental/Arial Bold.ttf", 6.0, out)
    duration, width, height = video_size(out)
    assert (width, height) == (1080, 1350) and 5.5 <= duration <= 6.5


def test_a_sixty_second_still_reel_is_repeated_from_a_short_clip(tmp_path):
    from social_app.media_store import render_still_reel, video_size

    out = tmp_path / "long.mp4"
    render_still_reel(photo_bytes(), "Come as you are.", "/System/Library/Fonts/Supplemental/Arial Bold.ttf", 60.0, out)
    duration, width, height = video_size(out)
    assert (width, height) == (1080, 1350) and 59.5 <= duration <= 60.5


def test_the_same_reel_made_twice_does_not_clash_with_the_stored_file(session, tmp_path):
    from social_app.media_store import save_upload

    data = photo_bytes()
    first = save_upload(session, str(tmp_path / "uploads"), "a.jpg", data, NOW)
    second = save_upload(session, str(tmp_path / "uploads"), "b.jpg", data, NOW)
    assert first.id == second.id


def test_a_reel_is_as_long_as_its_track_but_never_over_sixty_seconds():
    from social_app.api import reel_seconds

    assert reel_seconds(45) == 45
    assert reel_seconds(180) == 60
    assert reel_seconds(1) == 3
    assert reel_seconds(None) == 10


def test_a_reel_made_from_a_photo_is_served_as_it_is(tmp_path):
    from social_app.media_store import post_video_bytes

    folder = tmp_path / "uploads"
    folder.mkdir()
    (folder / "reel.mp4").write_bytes(b"already-rendered reel bytes")
    media = Media(id=99, drive_file_id="upload:reel.mp4", sha256="z" * 64, kind="video", width=1080, height=1350)
    assert post_video_bytes(media, "Caption.", str(folder), "/no/font.ttf", prerendered=True) == b"already-rendered reel bytes"


def test_the_review_preview_plays_the_music_track_with_the_picture(tmp_path):
    from social_app.media_store import mix_track, video_size

    picture = make_video(tmp_path / "picture.mp4", 4)
    track_path = tmp_path / "track.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
                    "-c:a", "aac", str(track_path)], check=True, capture_output=True, timeout=120)
    track = track_path.read_bytes()
    mixed = tmp_path / "mixed.mp4"
    mixed.write_bytes(mix_track(picture, track))
    duration, width, height = video_size(mixed)
    assert (width, height) == (320, 240) and 3.5 <= duration <= 4.5
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type",
                            "-of", "csv=p=0", str(mixed)], capture_output=True, text=True)
    assert "audio" in probe.stdout
