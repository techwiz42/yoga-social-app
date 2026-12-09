import json
import logging
import time
from collections.abc import Callable
from typing import Any

import httpx

log = logging.getLogger(__name__)

from .comments import IncomingComment

GRAPH_HOST = "https://graph.facebook.com"
PLATFORMS = ("instagram",)


class MetaError(Exception):
    pass


class MetaClient:
    """Client for the Instagram professional account, through Unified Login (graph.facebook.com). Requests carry the token
    in the Authorization header, never in the URL, so it stays out of logs."""

    def __init__(
        self,
        http: httpx.Client,
        *,
        graph_version: str,
        token: str,
        ig_user_id: str,
        poll_every: float = 60.0,
        give_up_after: float = 300.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._http = http
        self._base = f"{GRAPH_HOST}/{graph_version}"
        self._headers = {"Authorization": f"Bearer {token}"}
        self._ig = ig_user_id
        self._poll_every = poll_every
        self._give_up_after = give_up_after
        self._sleep = sleep
        self._clock = clock

    def publish(self, platform: str, caption: str, image_url: str, media_type: str | None = None,
                audio_id: str | None = None, keep_video_sound: bool = False) -> str:
        self._require_instagram(platform)
        if media_type in ("VIDEO", "REELS"):
            # Videos publish as Reels, the only media type the Audio API attaches music to.
            body: dict[str, Any] = {"media_type": "REELS", "video_url": image_url, "caption": caption}
            if audio_id:
                audio: dict[str, Any] = {"audio_id": audio_id}
                if keep_video_sound:
                    audio.update(video_volume=100, audio_volume=20)
                body["audio_configuration"] = json.dumps(audio)
        else:
            body = {"image_url": image_url, "caption": caption}
        container = self._request("POST", f"/{self._ig}/media", body)["id"]
        self._wait_until_ready(container)
        return self._request("POST", f"/{self._ig}/media_publish", {"creation_id": container})["id"]

    def search_audio(self, query: str = "", audio_type: str = "music") -> list[dict[str, str]]:
        """Music the Instagram Audio API returns for this account (only audio licensed for third-party use)."""
        params: dict[str, Any] = {"audio_type": audio_type, "user_id": self._ig}
        if query.strip():
            params["search_query"] = query.strip()
        body = self._request("GET", "/ig_audio", params=params)
        items = body.get("audio") if isinstance(body.get("audio"), list) else body.get("data")
        items = items if isinstance(items, list) else []
        first = items[0] if items else None
        log.warning("ig_audio reply shape: top-level keys=%s, items=%s, first item keys=%s",
                    sorted(body.keys()), len(items),
                    sorted(first.keys()) if isinstance(first, dict) else type(first).__name__)
        tracks = []
        for item in items:
            track_id = item.get("audio_id") or item.get("id")
            if not track_id:
                continue
            tracks.append({"id": str(track_id),
                           "title": str(item.get("title") or item.get("name") or "Untitled track"),
                           "artist": str(item.get("display_artist") or item.get("artist") or ""),
                           "preview_url": str(item.get("download_url") or ""),
                           "duration_seconds": int(float(item.get("duration_in_ms") or 0) / 1000)})
        return tracks

    def list_comments(self, platform: str, platform_post_id: str) -> list[IncomingComment]:
        self._require_instagram(platform)
        comments: list[IncomingComment] = []
        body = self._request("GET", f"/{platform_post_id}/comments", params={"fields": "id,text,username"})
        while True:
            for item in body.get("data", []):
                if item.get("text") is None:
                    continue
                comments.append(IncomingComment(platform_comment_id=item["id"], author=item.get("username"),
                                                text=item["text"]))
            next_url = (body.get("paging") or {}).get("next")
            if not next_url:
                return comments
            body = self._request_url("GET", next_url)

    def list_media(self, limit: int = 40) -> list[dict[str, Any]]:
        """The account's own recent posts, newest first, with the fields used to learn its style."""
        fields = "id,caption,media_type,media_url,timestamp,permalink"
        posts: list[dict[str, Any]] = []
        body = self._request("GET", f"/{self._ig}/media", params={"fields": fields, "limit": 25})
        while True:
            posts.extend(body.get("data", []))
            next_url = (body.get("paging") or {}).get("next")
            if not next_url or len(posts) >= limit:
                return posts[:limit]
            body = self._request_url("GET", next_url)

    def reply(self, platform: str, platform_comment_id: str, text: str) -> None:
        self._require_instagram(platform)
        self._request("POST", f"/{platform_comment_id}/replies", {"message": text})

    @staticmethod
    def _require_instagram(platform: str) -> None:
        if platform not in PLATFORMS:
            raise MetaError(f"unsupported platform {platform!r}; this app posts to Instagram only")

    def _wait_until_ready(self, container: str) -> None:
        started = self._clock()
        while True:
            status = self._request("GET", f"/{container}", params={"fields": "status_code"}).get("status_code")
            if status == "FINISHED":
                return
            if status in {"ERROR", "EXPIRED"}:
                raise MetaError(f"Instagram container {container} ended with status {status}")
            if self._clock() - started > self._give_up_after:
                raise MetaError(f"Instagram container {container} was not ready within {self._give_up_after:.0f}s")
            self._sleep(self._poll_every)

    def _request(self, method: str, path: str, data: dict[str, Any] | None = None,
                 params: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._request_url(method, f"{self._base}{path}", data=data, params=params)

    def _request_url(self, method: str, url: str, data: dict[str, Any] | None = None,
                     params: dict[str, Any] | None = None) -> dict[str, Any]:
        response = self._http.request(method, url, data=data, params=params, headers=self._headers)
        try:
            body = response.json() if response.content else {}
        except ValueError:
            body = {}
        if response.status_code >= 400:
            message = body.get("error", {}).get("message", f"HTTP {response.status_code}")
            raise MetaError(message)
        return body
