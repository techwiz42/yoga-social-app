from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy.orm import Session

from .models import AuditEntry, InboxItem, Setting
from .tokens import decrypt, encrypt

GRAPH_HOST = "https://graph.facebook.com"
REFRESH_WITHIN = timedelta(days=14)
TOKEN_SETTING = "meta_token"


class TokenError(Exception):
    pass


@dataclass(frozen=True)
class TokenStatus:
    state: str  # "ok", "refreshed", "needs_attention"
    expires_at: datetime | None


def store_token(session: Session, key: bytes, token: str) -> None:
    row = session.get(Setting, TOKEN_SETTING)
    value = encrypt(key, token)
    if row is None:
        session.add(Setting(key=TOKEN_SETTING, value_json=value))
    else:
        row.value_json = value
    session.commit()


def load_token(session: Session, key: bytes) -> str:
    row = session.get(Setting, TOKEN_SETTING)
    if row is None:
        raise TokenError("no Meta token is stored")
    return decrypt(key, row.value_json)


def _debug(http: httpx.Client, graph_version: str, token: str, app_id: str, app_secret: str) -> dict:
    response = http.get(f"{GRAPH_HOST}/{graph_version}/debug_token", params={"input_token": token},
                        headers={"Authorization": f"Bearer {app_id}|{app_secret}"})
    if response.status_code >= 400:
        raise TokenError(response.json().get("error", {}).get("message", f"HTTP {response.status_code}"))
    return response.json()["data"]


def _exchange(http: httpx.Client, graph_version: str, token: str, app_id: str, app_secret: str) -> str:
    response = http.get(f"{GRAPH_HOST}/{graph_version}/oauth/access_token", params={
        "grant_type": "fb_exchange_token", "client_id": app_id, "client_secret": app_secret,
        "fb_exchange_token": token,
    })
    if response.status_code >= 400:
        raise TokenError(response.json().get("error", {}).get("message", f"HTTP {response.status_code}"))
    return response.json()["access_token"]


def _alert(session: Session, detail: str) -> None:
    session.add(InboxItem(kind="owner_alert", source_ref="meta_token", detail=detail))
    session.add(AuditEntry(actor="system", action="owner_alert", target="meta_token", detail_json={"detail": detail}))
    session.commit()


def check_token(session: Session, http: httpx.Client, *, graph_version: str, app_id: str, app_secret: str,
                key: bytes, now: datetime) -> TokenStatus:
    """Check the stored Meta token once a day. Refresh it when it expires within 14 days; if that fails, alert the
    owner. A token that Meta reports as invalid is also an alert."""
    token = load_token(session, key)
    try:
        data = _debug(http, graph_version, token, app_id, app_secret)
    except (TokenError, httpx.HTTPError) as exc:
        _alert(session, f"Meta token check failed: {exc}")
        return TokenStatus(state="needs_attention", expires_at=None)

    if not data.get("is_valid", False):
        _alert(session, "Meta reports the stored token is no longer valid; a new token is needed.")
        return TokenStatus(state="needs_attention", expires_at=None)

    expires_at_unix = int(data.get("expires_at") or 0)
    if expires_at_unix == 0:
        return TokenStatus(state="ok", expires_at=None)
    expires_at = datetime.fromtimestamp(expires_at_unix, tz=timezone.utc).replace(tzinfo=None)
    if expires_at - now > REFRESH_WITHIN:
        return TokenStatus(state="ok", expires_at=expires_at)

    try:
        fresh = _exchange(http, graph_version, token, app_id, app_secret)
    except (TokenError, httpx.HTTPError) as exc:
        _alert(session, f"Meta token expires {expires_at:%Y-%m-%d} and could not be refreshed: {exc}")
        return TokenStatus(state="needs_attention", expires_at=expires_at)
    store_token(session, key, fresh)
    return TokenStatus(state="refreshed", expires_at=None)
