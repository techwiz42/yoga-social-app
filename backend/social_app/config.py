import base64
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    live_publishing: bool
    meta_graph_version: str | None
    meta_app_id: str | None
    meta_app_secret: str | None
    meta_ig_user_id: str | None
    meta_page_id: str | None
    token_key: bytes | None
    public_base_url: str | None
    image_url_secret: bytes | None

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Settings":
        e = os.environ if env is None else env
        raw_key = e.get("TOKEN_ENC_KEY")
        return cls(
            live_publishing=e.get("LIVE_PUBLISHING", "").strip().lower() in {"1", "true", "yes"},
            meta_graph_version=e.get("META_GRAPH_VERSION") or None,
            meta_app_id=e.get("META_APP_ID") or None,
            meta_app_secret=e.get("META_APP_SECRET") or None,
            meta_ig_user_id=e.get("META_IG_USER_ID") or None,
            meta_page_id=e.get("META_PAGE_ID") or None,
            token_key=_decode_key(raw_key) if raw_key else None,
            public_base_url=e.get("PUBLIC_BASE_URL") or None,
            image_url_secret=_secret(e.get("IMAGE_URL_SECRET")),
        )


def _decode_key(value: str) -> bytes:
    key = base64.b64decode(value, validate=True)
    if len(key) != 32:
        raise ValueError("TOKEN_ENC_KEY must decode to 32 bytes")
    return key


def _secret(value: str | None) -> bytes | None:
    if not value:
        return None
    if len(value) < 32:
        raise ValueError("IMAGE_URL_SECRET must be at least 32 characters")
    return value.encode("utf-8")
