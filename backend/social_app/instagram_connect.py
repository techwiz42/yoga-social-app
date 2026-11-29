import secrets
from datetime import datetime, timedelta
from urllib.parse import urlencode

import httpx
from sqlalchemy.orm import Session

from .models import Setting
from .token_check import TokenError, alert_owner, load_token, store_token

AUTHORIZE_URL = "https://www.instagram.com/oauth/authorize"
SHORT_TOKEN_URL = "https://api.instagram.com/oauth/access_token"
LONG_TOKEN_URL = "https://graph.instagram.com/access_token"
REFRESH_URL = "https://graph.instagram.com/refresh_access_token"
SCOPES = ("instagram_business_basic", "instagram_business_content_publish", "instagram_business_manage_comments")
REFRESH_AFTER = timedelta(hours=24)
STATE_SETTING = "ig_oauth_state"
USER_SETTING = "ig_user_id"
EXPIRES_SETTING = "ig_token_expires_at"
REFRESHED_SETTING = "ig_token_refreshed_at"
USERNAME_SETTING = "ig_username"
INSTAGRAM_GRAPH = "https://graph.instagram.com"


def _set(session: Session, key: str, value) -> None:
    row = session.get(Setting, key)
    if row is None:
        session.add(Setting(key=key, value_json=value))
    else:
        row.value_json = value


def _body(response: httpx.Response) -> dict:
    try:
        data = response.json()
    except ValueError as exc:
        raise TokenError(f"Instagram answered {response.status_code} without JSON") from exc
    if response.status_code >= 400:
        message = (data.get("error_message") or (data.get("error") or {}).get("message")
                   or f"HTTP {response.status_code}")
        raise TokenError(message)
    if isinstance(data.get("data"), list) and data["data"]:
        return data["data"][0]
    return data


class InstagramConnector:
    """Connects the Instagram professional account with Instagram Login, and keeps its long-lived token current. The
    owner connects once; the token is stored encrypted, and refreshed through Instagram's refresh endpoint."""

    def __init__(self, http: httpx.Client, app_id: str, app_secret: str, redirect_uri: str, key: bytes):
        self._http = http
        self._app_id = app_id
        self._app_secret = app_secret
        self._redirect_uri = redirect_uri
        self._key = key

    def start(self, session: Session) -> str:
        state = secrets.token_urlsafe(24)
        _set(session, STATE_SETTING, state)
        session.commit()
        query = urlencode({"client_id": self._app_id, "redirect_uri": self._redirect_uri,
                           "response_type": "code", "scope": ",".join(SCOPES), "state": state})
        return f"{AUTHORIZE_URL}?{query}"

    def finish(self, session: Session, code: str, state: str, now: datetime) -> str:
        expected = session.get(Setting, STATE_SETTING)
        if expected is None or not secrets.compare_digest(str(expected.value_json), state):
            raise TokenError("the connection link has expired or was already used; start again")
        session.delete(expected)
        session.commit()

        short = _body(self._http.post(SHORT_TOKEN_URL, data={
            "client_id": self._app_id, "client_secret": self._app_secret, "grant_type": "authorization_code",
            "redirect_uri": self._redirect_uri, "code": code}))
        long = _body(self._http.get(LONG_TOKEN_URL, params={
            "grant_type": "ig_exchange_token", "client_secret": self._app_secret,
            "access_token": short["access_token"]}))
        user_id = str(short.get("user_id") or long.get("user_id"))
        store_token(session, self._key, long["access_token"])
        profile = _body(self._http.get(f"{INSTAGRAM_GRAPH}/me", params={"fields": "user_id,username"},
                                       headers={"Authorization": f"Bearer {long['access_token']}"}))
        _set(session, USER_SETTING, user_id)
        _set(session, USERNAME_SETTING, profile.get("username", ""))
        _set(session, EXPIRES_SETTING, (now + timedelta(seconds=int(long.get("expires_in", 0)))).isoformat())
        _set(session, REFRESHED_SETTING, now.isoformat())
        session.commit()
        return user_id

    def refresh_if_due(self, session: Session, now: datetime) -> str:
        """Renew the token if it is at least a day old. Returns 'ok', 'refreshed', or 'needs_attention'. A failed
        refresh alerts the owner, and the old token is kept until it expires."""
        refreshed = session.get(Setting, REFRESHED_SETTING)
        if refreshed is not None and now - datetime.fromisoformat(refreshed.value_json) < REFRESH_AFTER:
            return "ok"
        try:
            token = load_token(session, self._key)
            fresh = _body(self._http.get(REFRESH_URL, params={"grant_type": "ig_refresh_token",
                                                             "access_token": token}))
        except (TokenError, httpx.HTTPError) as exc:
            alert_owner(session, f"The Instagram connection could not be refreshed: {exc}. Connect the account again.")
            return "needs_attention"
        store_token(session, self._key, fresh["access_token"])
        _set(session, EXPIRES_SETTING, (now + timedelta(seconds=int(fresh.get("expires_in", 0)))).isoformat())
        _set(session, REFRESHED_SETTING, now.isoformat())
        session.commit()
        return "refreshed"
