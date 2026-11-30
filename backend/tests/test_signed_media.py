import io
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from social_app.db import utcnow
from social_app.media_server import build_router
from social_app.models import Media, Post
from social_app.publishing import run_publishing
from social_app.signed_urls import make_image_url_for, make_post_image_url_for, sign, verify
from tests.test_publishing import FakePublisher

SECRET = b"s" * 32
BASE = "https://media.test"
NOW = datetime(2026, 12, 1, 12, 0)


def jpeg(size=(800, 600)):
    buffer = io.BytesIO()
    Image.new("RGB", size, (90, 140, 120)).save(buffer, format="JPEG")
    return buffer.getvalue()


class DriveStub:
    def __init__(self, data):
        self.data = data

    def download(self, file_id):
        return self.data

    def list_files(self, folder_id):
        return []


def parts(url):
    query = parse_qs(urlsplit(url).query)
    return int(query["exp"][0]), query["sig"][0]


# ---- signing ------------------------------------------------------------------------------------------------

def test_a_signed_url_verifies_for_its_own_photo_and_format():
    url = sign(BASE, SECRET, 7, "4x5", NOW)
    expires, sig = parts(url)
    assert verify(SECRET, 7, "4x5", expires, sig, NOW + timedelta(minutes=5))


def test_a_signature_is_not_valid_for_another_photo_or_format():
    url = sign(BASE, SECRET, 7, "4x5", NOW)
    expires, sig = parts(url)
    assert not verify(SECRET, 8, "4x5", expires, sig, NOW)
    assert not verify(SECRET, 7, "1x1", expires, sig, NOW)


def test_a_signature_from_another_secret_is_refused():
    url = sign(BASE, SECRET, 7, "4x5", NOW)
    expires, sig = parts(url)
    assert not verify(b"x" * 32, 7, "4x5", expires, sig, NOW)


def test_an_expired_signature_is_refused():
    url = sign(BASE, SECRET, 7, "4x5", NOW)
    expires, sig = parts(url)
    assert not verify(SECRET, 7, "4x5", expires, sig, NOW + timedelta(hours=2))


def test_stories_format_is_not_signed_for_feed_publishing():
    with pytest.raises(ValueError, match="not a feed format"):
        sign(BASE, SECRET, 7, "9x16", NOW)


def test_the_publisher_gets_a_signed_feed_url():
    url = make_image_url_for(BASE, SECRET, lambda: NOW)(7)
    assert url.startswith(f"{BASE}/media/7/4x5?")
    expires, sig = parts(url)
    assert verify(SECRET, 7, "4x5", expires, sig, NOW)


# ---- serving ------------------------------------------------------------------------------------------------

@pytest.fixture
def client(session, session_factory):
    session.add(Media(id=1, drive_file_id="file-1", sha256="a" * 64, width=800, height=600,
                      people_present=False, has_release=False))
    session.add(Media(id=2, drive_file_id="file-2", sha256="b" * 64, width=800, height=600,
                      people_present=True, has_release=True))
    session.add(Media(id=3, drive_file_id="file-3", sha256="c" * 64, width=800, height=600,
                      people_present=True, has_release=False))
    session.commit()
    app = FastAPI()
    app.include_router(build_router(session_factory, DriveStub(jpeg()), SECRET, lambda: NOW))
    return TestClient(app), session


def fetch(client, media_id, fmt="4x5", at=NOW, secret=SECRET):
    url = sign(BASE, secret, media_id, fmt, at)
    expires, sig = parts(url)
    return client.get(f"/media/{media_id}/{fmt}", params={"exp": expires, "sig": sig})


def test_a_valid_request_gets_the_crop_as_a_jpeg_that_is_not_cached(client):
    test_client, _ = client
    response = fetch(test_client, 1)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert response.headers["cache-control"] == "no-store"
    image = Image.open(io.BytesIO(response.content))
    assert round(image.width / image.height, 2) == 0.8


def test_a_missing_or_forged_signature_is_refused(client):
    test_client, _ = client
    assert test_client.get("/media/1/4x5", params={"exp": 9999999999, "sig": "00"}).status_code == 403
    assert fetch(test_client, 1, secret=b"x" * 32).status_code == 403


def test_an_expired_link_is_refused(client):
    test_client, _ = client
    assert fetch(test_client, 1, at=NOW - timedelta(hours=3)).status_code == 403


def test_a_photo_with_people_and_no_release_is_never_served(client):
    test_client, _ = client
    assert fetch(test_client, 3).status_code == 403


def test_a_photo_with_people_and_a_release_is_served(client):
    test_client, _ = client
    assert fetch(test_client, 2).status_code == 200


def test_losing_a_release_stops_a_photo_being_served_even_with_a_valid_link(client):
    test_client, session = client
    assert fetch(test_client, 2).status_code == 200
    media = session.get(Media, 2)
    media.has_release = False
    session.commit()
    assert fetch(test_client, 2).status_code == 403


def test_an_unknown_photo_is_not_found(client):
    test_client, _ = client
    assert fetch(test_client, 999).status_code == 404


def test_a_stories_format_is_refused_by_the_route(client):
    test_client, _ = client
    assert test_client.get("/media/1/9x16", params={"exp": 9999999999, "sig": "00"}).status_code == 403


# ---- publishing uses the signed URL ---------------------------------------------------------------------------

def test_a_due_post_is_published_with_a_signed_image_link(session):
    session.add(Media(id=1, drive_file_id="file-1", sha256="a" * 64, width=800, height=600,
                      people_present=False, has_release=False))
    session.add(Post(status="approved", platforms=["instagram"], caption="Hi.", hashtags=[], media_ids=[1],
                     scheduled_at=utcnow() - timedelta(minutes=5)))
    session.commit()
    publisher = FakePublisher()
    run_publishing(session, publisher, make_post_image_url_for(BASE, SECRET, utcnow), utcnow(), dry_run=False)
    _, _, image_url, _ = publisher.calls[0]
    assert image_url.startswith(f"{BASE}/posts/")
    assert "/image?" in image_url and "sig=" in image_url and "exp=" in image_url
