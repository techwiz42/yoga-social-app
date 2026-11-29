import json

import httpx
import pytest

from social_app.meta import MetaClient, MetaError

# Response bodies below are written by hand from the documented shapes of the Graph API. They are not recordings
# from a real account; the first live run against a test account is the check that they match.

TOKEN = "EAAB-test-token"


def client_with(handler, *, sleeps=None, clock_values=None):
    transport = httpx.MockTransport(handler)
    http = httpx.Client(transport=transport)
    clock_iter = iter(clock_values or [0.0] * 1000)
    return MetaClient(
        http, graph_version="v99.0", token=TOKEN, ig_user_id="17841", page_id="106",
        poll_every=5, give_up_after=60,
        sleep=(sleeps.append if sleeps is not None else (lambda _s: None)),
        clock=lambda: next(clock_iter),
    )


def test_instagram_is_a_container_then_a_publish_step():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path, dict(request.url.params), request.content.decode()))
        if request.method == "POST" and request.url.path.endswith("/17841/media"):
            return httpx.Response(200, json={"id": "container-1"})
        if request.method == "GET" and request.url.path.endswith("/container-1"):
            return httpx.Response(200, json={"status_code": "FINISHED"})
        if request.method == "POST" and request.url.path.endswith("/17841/media_publish"):
            return httpx.Response(200, json={"id": "ig-media-9"})
        return httpx.Response(404, json={"error": {"message": "unexpected"}})

    result = client_with(handler).publish("instagram", "Join us.", "https://images.test/1.jpg")
    assert result == "ig-media-9"
    assert seen[0][1] == "/v99.0/17841/media"
    assert "image_url=https%3A%2F%2Fimages.test%2F1.jpg" in seen[0][3]
    assert seen[2][1] == "/v99.0/17841/media_publish" and "creation_id=container-1" in seen[2][3]


def test_the_token_is_sent_in_the_header_and_never_in_the_url():
    def handler(request):
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        assert "access_token" not in str(request.url)
        return httpx.Response(200, json={"id": "x", "status_code": "FINISHED"})

    client_with(handler).publish("facebook", "Hi", "https://images.test/1.jpg")


def test_instagram_waits_while_the_container_is_in_progress():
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


def test_an_instagram_container_that_errors_is_reported():
    def handler(request):
        if request.method == "POST":
            return httpx.Response(200, json={"id": "c"})
        return httpx.Response(200, json={"status_code": "ERROR"})

    with pytest.raises(MetaError, match="ERROR"):
        client_with(handler).publish("instagram", "x", "https://i/1.jpg")


def test_an_instagram_container_that_never_finishes_is_given_up_on():
    def handler(request):
        if request.method == "POST":
            return httpx.Response(200, json={"id": "c"})
        return httpx.Response(200, json={"status_code": "IN_PROGRESS"})

    with pytest.raises(MetaError, match="not ready"):
        client_with(handler, clock_values=[0, 10, 30, 70]).publish("instagram", "x", "https://i/1.jpg")


def test_facebook_photo_post_returns_the_post_id():
    def handler(request):
        assert request.url.path == "/v99.0/106/photos"
        body = dict(item.split("=", 1) for item in request.content.decode().split("&"))
        assert body["published"] == "true"
        return httpx.Response(200, json={"id": "photo-1", "post_id": "106_555"})

    assert client_with(handler).publish("facebook", "Hi", "https://images.test/1.jpg") == "106_555"


def test_a_graph_error_becomes_a_meta_error_with_its_message():
    def handler(request):
        return httpx.Response(400, json={"error": {"message": "Invalid image URL", "code": 100}})

    with pytest.raises(MetaError, match="Invalid image URL"):
        client_with(handler).publish("facebook", "Hi", "https://bad")


def test_an_unknown_platform_is_refused_without_a_request():
    def handler(request):
        raise AssertionError("no request should be made")

    with pytest.raises(MetaError, match="unknown platform"):
        client_with(handler).publish("tiktok", "x", "https://i/1.jpg")


def test_error_bodies_that_are_not_json_still_raise_a_meta_error():
    def handler(request):
        return httpx.Response(502, content=b"<html>bad gateway</html>")

    with pytest.raises(MetaError, match="HTTP 502"):
        client_with(handler).publish("facebook", "Hi", "https://i/1.jpg")


def test_unicode_captions_arrive_intact():
    from urllib.parse import parse_qs

    captured = {}

    def handler(request):
        captured["body"] = request.content.decode()
        return httpx.Response(200, json={"id": "p", "post_id": "p"})

    client_with(handler).publish("facebook", "Namast\u00e9 \u2014 calm \U0001F33F", "https://i/1.jpg")
    assert parse_qs(captured["body"])["caption"] == ["Namast\u00e9 \u2014 calm \U0001F33F"]
