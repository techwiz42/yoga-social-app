import time
from collections.abc import Callable
from typing import Any

import httpx

from .comments import IncomingComment

GRAPH_HOST = "https://graph.facebook.com"
PLATFORMS = ("instagram", "facebook")


class MetaError(Exception):
    pass


class MetaClient:
    """Publishes single-image posts through the Graph API. Instagram needs a public image URL: Meta fetches
    the file itself, then the post is published in a second step. Requests carry the token in the
    Authorization header, never in the URL, so it stays out of logs."""

    def __init__(
        self,
        http: httpx.Client,
        *,
        graph_version: str,
        token: str,
        ig_user_id: str,
        page_id: str,
        poll_every: float = 60.0,
        give_up_after: float = 300.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._http = http
        self._base = f"{GRAPH_HOST}/{graph_version}"
        self._headers = {"Authorization": f"Bearer {token}"}
        self._ig = ig_user_id
        self._page = page_id
        self._poll_every = poll_every
        self._give_up_after = give_up_after
        self._sleep = sleep
        self._clock = clock

    def publish(self, platform: str, caption: str, image_url: str) -> str:
        if platform == "instagram":
            return self._publish_instagram(caption, image_url)
        if platform == "facebook":
            return self._publish_facebook(caption, image_url)
        raise MetaError(f"unknown platform {platform!r}")

    def list_comments(self, platform: str, platform_post_id: str) -> list[IncomingComment]:
        if platform == "instagram":
            path = f"/{platform_post_id}/comments"
            fields = {"fields": "id,text,username"}
            author_key = "username"
        elif platform == "facebook":
            path = f"/{platform_post_id}/comments"
            fields = {"fields": "id,message,from{name}"}
            author_key = None
        else:
            raise MetaError(f"unknown platform {platform!r}")
        comments: list[IncomingComment] = []
        body = self._request("GET", path, params=fields)
        while True:
            for item in body.get("data", []):
                text = item.get("text") if platform == "instagram" else item.get("message")
                if text is None:
                    continue
                author = item.get(author_key) if author_key else (item.get("from") or {}).get("name")
                comments.append(IncomingComment(platform_comment_id=item["id"], author=author, text=text))
            next_url = (body.get("paging") or {}).get("next")
            if not next_url:
                return comments
            body = self._request_url("GET", next_url)

    def reply(self, platform: str, platform_comment_id: str, text: str) -> None:
        if platform == "instagram":
            self._request("POST", f"/{platform_comment_id}/replies", {"message": text})
        elif platform == "facebook":
            self._request("POST", f"/{platform_comment_id}/comments", {"message": text})
        else:
            raise MetaError(f"unknown platform {platform!r}")

    def _publish_instagram(self, caption: str, image_url: str) -> str:
        container = self._request("POST", f"/{self._ig}/media", {"image_url": image_url, "caption": caption})["id"]
        self._wait_until_ready(container)
        return self._request("POST", f"/{self._ig}/media_publish", {"creation_id": container})["id"]

    def _publish_facebook(self, caption: str, image_url: str) -> str:
        response = self._request("POST", f"/{self._page}/photos",
                                 {"url": image_url, "caption": caption, "published": "true"})
        return response.get("post_id") or response["id"]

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
