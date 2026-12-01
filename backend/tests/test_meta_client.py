import json

import httpx
import pytest

from social_app.meta import MetaClient, MetaError

# Bodies are hand-written from the documented Instagram Login shapes, not recordings from a real account.

TOKEN = "IGQV-test-token"


def client_with(handler, *, sleeps=None, clock_values=None):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    clock_iter = iter(clock_values or [0.0] * 1000)
    return MetaClient(http, graph_version="v99.0", token=TOKEN, ig_user_id="17841", poll_every=5, give_up_after=60,
                      sleep=(sleeps.append if sleeps is not None else (lambda _s: None)),
                      clock=lambda: next(clock_iter))


def test_publishing_is_a_container_then_a_publish_step_on_the_instagram_host():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.host, request.url.path, request.content.decode()))
        if request.method == "POST" and request.url.path.endswith("/17841/media"):
            return httpx.Response(200, json={"id": "container-1"})
        if request.method == "GET" and request.url.path.endswith("/container-1"):
            return httpx.Response(200, json={"status_code": "FINISHED"})
        return httpx.Response(200, json={"id": "ig-media-9"})

    assert client_with(handler).publish("instagram", "Join us.", "https://images.test/1.jpg") == "ig-media-9"
    assert seen[0][1] == "graph.facebook.com" and seen[0][2] == "/v99.0/17841/media"
    assert "image_url=https%3A%2F%2Fimages.test%2F1.jpg" in seen[0][3]
    assert seen[-1][2] == "/v99.0/17841/media_publish" and "creation_id=container-1" in seen[-1][3]


def test_the_token_is_sent_in_the_header_and_never_in_the_url():
    def handler(request):
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        assert "access_token" not in str(request.url)
        return httpx.Response(200, json={"id": "x", "status_code": "FINISHED"})

    client_with(handler).publish("instagram", "Hi", "https://images.test/1.jpg")


def test_publishing_waits_while_the_container_is_in_progress():
    statuses = iter(["IN_PROGRESS", "IN_PROGRESS", "FINISHED"])
    sleeps = []

    def handler(request):
        if request.url.path.endswith("/media") and request.method == "POST":
            return httpx.Response(200, json={"id": "c"})
        if request.method == "GET":
            return httpx.Response(200, json={"status_code": next(statuses)})
        return httpx.Response(200, json={"id": "m"})

    assert client_with(handler, sleeps=sleeps).publish("instagram", "x", "https://i/1.jpg") == "m"
    assert sleeps == [5, 5]


def test_a_container_that_errors_is_reported():
    def handler(request):
        if request.method == "POST":
            return httpx.Response(200, json={"id": "c"})
        return httpx.Response(200, json={"status_code": "ERROR"})

    with pytest.raises(MetaError, match="ERROR"):
        client_with(handler).publish("instagram", "x", "https://i/1.jpg")


def test_a_container_that_never_finishes_is_given_up_on():
    def handler(request):
        if request.method == "POST":
            return httpx.Response(200, json={"id": "c"})
        return httpx.Response(200, json={"status_code": "IN_PROGRESS"})

    with pytest.raises(MetaError, match="not ready"):
        client_with(handler, clock_values=[0, 10, 30, 70]).publish("instagram", "x", "https://i/1.jpg")


def test_a_graph_error_becomes_a_meta_error_with_its_message():
    def handler(request):
        return httpx.Response(400, json={"error": {"message": "Invalid image URL", "code": 100}})

    with pytest.raises(MetaError, match="Invalid image URL"):
        client_with(handler).publish("instagram", "Hi", "https://bad")


def test_a_facebook_target_is_refused_without_a_request():
    def handler(request):
        raise AssertionError("no request should be made")

    with pytest.raises(MetaError, match="Instagram only"):
        client_with(handler).publish("facebook", "x", "https://i/1.jpg")


def test_error_bodies_that_are_not_json_still_raise_a_meta_error():
    def handler(request):
        return httpx.Response(502, content=b"<html>bad gateway</html>")

    with pytest.raises(MetaError, match="HTTP 502"):
        client_with(handler).publish("instagram", "Hi", "https://i/1.jpg")


def test_unicode_captions_arrive_intact():
    from urllib.parse import parse_qs

    captured = {}

    def handler(request):
        if request.method == "POST" and request.url.path.endswith("/media"):
            captured["body"] = request.content.decode()
            return httpx.Response(200, json={"id": "c"})
        return httpx.Response(200, json={"id": "m", "status_code": "FINISHED"})

    client_with(handler).publish("instagram", "Namasté — calm \U0001F33F", "https://i/1.jpg")
    assert parse_qs(captured["body"])["caption"] == ["Namasté — calm \U0001F33F"]


def test_a_reel_with_music_is_created_with_the_audio_configuration_and_published():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path, dict(httpx.QueryParams(request.content.decode() or ""))))
        if request.url.path.endswith("/media") and request.method == "POST":
            return httpx.Response(200, json={"id": "container-9"})
        if request.url.path.endswith("/container-9"):
            return httpx.Response(200, json={"status_code": "FINISHED"})
        return httpx.Response(200, json={"id": "media-77"})

    client = client_with(handler)
    media_id = client.publish("instagram", "Come as you are.", "https://media.test/videos/1?sig=x",
                              media_type="REELS", audio_id="587784541076604")
    assert media_id == "media-77"
    creation = next(body for method, path, body in seen if path.endswith("/media") and method == "POST")
    assert creation["media_type"] == "REELS"
    assert json.loads(creation["audio_configuration"]) == {"audio_id": "587784541076604"}


def test_music_search_asks_the_audio_library_and_returns_the_tracks():
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"audio": [{"audio_id": "587784541076604", "title": "Quiet Morning",
                                                   "display_artist": "A. Artist"}, {"name": "No id here"}]})

    client = client_with(handler)
    tracks = client.search_audio("calm morning")
    assert seen[0]["audio_type"] == "music" and seen[0]["user_id"] == "17841" and seen[0]["search_query"] == "calm morning"
    assert tracks == [{"id": "587784541076604", "title": "Quiet Morning", "artist": "A. Artist", "preview_url": "", "duration_seconds": 0}]
