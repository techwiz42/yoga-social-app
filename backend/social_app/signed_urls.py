import hashlib
import hmac
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

# Instagram feed posts accept 4:5 to 1.91:1. Stories (9:16) are not published by this app.
FEED_FORMATS = {"4x5": (4, 5), "1x1": (1, 1)}
URL_LIFETIME = timedelta(minutes=60)


def _signature(secret: bytes, media_id: int, fmt: str, expires: int) -> str:
    message = f"{media_id}|{fmt}|{expires}".encode("utf-8")
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def sign(base_url: str, secret: bytes, media_id: int, fmt: str, now: datetime) -> str:
    if fmt not in FEED_FORMATS:
        raise ValueError(f"format {fmt!r} is not a feed format; use one of {sorted(FEED_FORMATS)}")
    expires = int((now + URL_LIFETIME).replace(tzinfo=timezone.utc).timestamp())
    sig = _signature(secret, media_id, fmt, expires)
    return f"{base_url.rstrip('/')}/media/{media_id}/{fmt}?exp={expires}&sig={sig}"


def verify(secret: bytes, media_id: int, fmt: str, expires: int, sig: str, now: datetime) -> bool:
    if fmt not in FEED_FORMATS:
        return False
    if int(now.replace(tzinfo=timezone.utc).timestamp()) > expires:
        return False
    return hmac.compare_digest(_signature(secret, media_id, fmt, expires), sig)


def make_image_url_for(base_url: str, secret: bytes, clock: Callable[[], datetime]) -> Callable[[int], str]:
    """The publisher's image source: a signed 4:5 crop URL for a media id, valid for the URL lifetime."""
    def image_url_for(media_id: int) -> str:
        return sign(base_url, secret, media_id, "4x5", clock())
    return image_url_for


def _post_signature(secret: bytes, post_id: int, expires: int) -> str:
    return hmac.new(secret, f"post|{post_id}|4x5|{expires}".encode("utf-8"), hashlib.sha256).hexdigest()


def sign_post(base_url: str, secret: bytes, post_id: int, now: datetime) -> str:
    expires = int((now + URL_LIFETIME).replace(tzinfo=timezone.utc).timestamp())
    sig = _post_signature(secret, post_id, expires)
    return f"{base_url.rstrip('/')}/posts/{post_id}/image?exp={expires}&sig={sig}"


def verify_post(secret: bytes, post_id: int, expires: int, sig: str, now: datetime) -> bool:
    if int(now.replace(tzinfo=timezone.utc).timestamp()) > expires:
        return False
    return hmac.compare_digest(_post_signature(secret, post_id, expires), sig)


def make_post_image_url_for(base_url: str, secret: bytes, clock: Callable[[], datetime]) -> Callable:
    """The publisher's image source for a post: a signed link to the rendered post image."""
    def image_url_for(post) -> str:
        return sign_post(base_url, secret, post.id, clock())
    return image_url_for


def _video_signature(secret: bytes, media_id: int, expires: int) -> str:
    return hmac.new(secret, f"video|{media_id}|{expires}".encode("utf-8"), hashlib.sha256).hexdigest()


def sign_video(base_url: str, secret: bytes, media_id: int, now: datetime) -> str:
    expires = int((now + URL_LIFETIME).replace(tzinfo=timezone.utc).timestamp())
    return f"{base_url.rstrip('/')}/videos/{media_id}?exp={expires}&sig={_video_signature(secret, media_id, expires)}"


def verify_video(secret: bytes, media_id: int, expires: int, sig: str, now: datetime) -> bool:
    if int(now.replace(tzinfo=timezone.utc).timestamp()) > expires:
        return False
    return hmac.compare_digest(_video_signature(secret, media_id, expires), sig)


def make_video_url_for(base_url: str, secret: bytes, clock: Callable[[], datetime]) -> Callable:
    def video_url_for(post) -> str:
        return sign_video(base_url, secret, post.media_ids[0], clock())
    return video_url_for
