import secrets
from datetime import datetime
from urllib.parse import urlencode

import httpx
from sqlalchemy.orm import Session

from .models import AuditEntry, InboxItem, Setting
from .token_check import TokenError, load_token, store_token

DIALOG_URL = "https://www.facebook.com/dialog/oauth"
GRAPH = "https://graph.facebook.com"
STATE_SETTING = "ig_oauth_state"
USER_SETTING = "ig_user_id"
USERNAME_SETTING = "ig_username"
CHECKED_SETTING = "ig_token_checked_at"
CHECK_AFTER_HOURS = 24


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
        raise TokenError(f"Meta answered {response.status_code} without JSON") from exc
    if response.status_code >= 400:
        message = (data.get("error") or {}).get("message") or f"HTTP {response.status_code}"
        raise TokenError(message)
    return data


class InstagramConnector:
    """Connects the studio's Instagram professional account through Unified Login (Facebook Login for Business). The
    owner or instructor starts it; the client signs in on Facebook or Instagram, selects the business portfolio and the
    account, and is sent back here with a code. The code becomes a system-user access token for that business."""

    def __init__(self, http: httpx.Client, app_id: str, app_secret: str, config_id: str, graph_version: str,
                 redirect_uri: str, key: bytes):
        self._http = http
        self._app_id = app_id
        self._app_secret = app_secret
        self._config_id = config_id
        self._version = graph_version
        self._redirect_uri = redirect_uri
        self._key = key

    def start(self, session: Session) -> str:
        state = secrets.token_urlsafe(24)
        _set(session, STATE_SETTING, state)
        session.commit()
        query = urlencode({"client_id": self._app_id, "config_id": self._config_id,
                           "redirect_uri": self._redirect_uri, "response_type": "code",
                           "override_default_response_type": "true", "state": state})
        return f"{DIALOG_URL}?{query}"

    def finish(self, session: Session, code: str, state: str, now: datetime) -> str:
        expected = session.get(Setting, STATE_SETTING)
        if expected is None or not secrets.compare_digest(str(expected.value_json), state):
            raise TokenError("the connection link has expired or was already used; start again")
        session.delete(expected)
        session.commit()

        token = _body(self._http.get(f"{GRAPH}/{self._version}/oauth/access_token", params={
            "client_id": self._app_id, "client_secret": self._app_secret, "code": code,
            "redirect_uri": self._redirect_uri}))["access_token"]
        accounts = _body(self._http.get(f"{GRAPH}/{self._version}/me/assigned_instagram_accounts",
                                        params={"fields": "id,username"},
                                        headers={"Authorization": f"Bearer {token}"})).get("data", [])
        if not accounts:
            raise TokenError("no Instagram account was shared; start again and select the account")
        account = accounts[0]
        store_token(session, self._key, token)
        _set(session, USER_SETTING, str(account["id"]))
        _set(session, USERNAME_SETTING, account.get("username", ""))
        _set(session, CHECKED_SETTING, now.isoformat())
        session.add(AuditEntry(actor="system", action="instagram_connected", target="instagram",
                               detail_json={"accounts_shared": len(accounts)}))
        session.commit()
        return str(account["id"])

    def check_if_due(self, session: Session, now: datetime) -> str:
        """Once a day, confirm the access token still reaches the account. A failure alerts the owner; the business
        owner has to connect the account again."""
        checked = session.get(Setting, CHECKED_SETTING)
        if checked is not None and (now - datetime.fromisoformat(checked.value_json)).total_seconds() < CHECK_AFTER_HOURS * 3600:
            return "ok"
        ig_id = session.get(Setting, USER_SETTING)
        try:
            token = load_token(session, self._key)
            _body(self._http.get(f"{GRAPH}/{self._version}/{ig_id.value_json}", params={"fields": "username"},
                                 headers={"Authorization": f"Bearer {token}"}))
        except (TokenError, httpx.HTTPError) as exc:
            session.add(InboxItem(kind="owner_alert", source_ref="instagram_token",
                                  detail=f"The Instagram connection failed its daily check: {exc}. Connect the account again."))
            session.commit()
            return "needs_attention"
        _set(session, CHECKED_SETTING, now.isoformat())
        session.commit()
        return "ok"
