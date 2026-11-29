import base64
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from social_app.config import Settings
from social_app.models import InboxItem, Setting
from social_app.tokens import TokenDecryptionError, decrypt, encrypt
from social_app.token_check import TOKEN_SETTING, load_token, store_token

KEY = bytes(range(32))
NOW = datetime(2026, 11, 28, 12, 0)


def unix(dt):
    return int(dt.replace(tzinfo=timezone.utc).timestamp())


# ---- encryption -----------------------------------------------------------------------------------------------

def test_a_token_round_trips_and_is_not_stored_in_plain_text():
    blob = encrypt(KEY, "EAAB-secret")
    assert "EAAB-secret" not in blob
    assert decrypt(KEY, blob) == "EAAB-secret"


def test_the_same_token_encrypts_differently_each_time():
    assert encrypt(KEY, "t") != encrypt(KEY, "t")


def test_a_different_key_cannot_decrypt():
    with pytest.raises(TokenDecryptionError):
        decrypt(bytes(32), encrypt(KEY, "t"))


def test_a_tampered_blob_is_refused():
    raw = bytearray(base64.b64decode(encrypt(KEY, "token-value")))
    raw[-1] ^= 0x01
    with pytest.raises(TokenDecryptionError):
        decrypt(KEY, base64.b64encode(bytes(raw)).decode())


# ---- configuration ------------------------------------------------------------------------------------------

def test_live_publishing_is_off_unless_explicitly_enabled():
    assert Settings.from_env({}).live_publishing is False
    assert Settings.from_env({"LIVE_PUBLISHING": "true"}).live_publishing is True


def test_the_token_key_must_be_32_bytes():
    good = base64.b64encode(KEY).decode()
    assert Settings.from_env({"TOKEN_ENC_KEY": good}).token_key == KEY
    with pytest.raises(ValueError, match="32 bytes"):
        Settings.from_env({"TOKEN_ENC_KEY": base64.b64encode(b"short").decode()})


# ---- Instagram connection (Unified Login) ------------------------------------------------------------------

from datetime import timedelta  # noqa: E402

from social_app.instagram_connect import CHECKED_SETTING, InstagramConnector, USER_SETTING  # noqa: E402
from social_app.token_check import TokenError  # noqa: E402

REDIRECT = "https://yogi.example.com/api/instagram/callback"


def connector(handler):
    return InstagramConnector(httpx.Client(transport=httpx.MockTransport(handler)), "app-id", "app-secret",
                              "config-123", "v27.0", REDIRECT, KEY)


def test_connecting_opens_the_facebook_dialog_with_the_configuration(session):
    from urllib.parse import parse_qs, urlsplit

    url = connector(lambda r: httpx.Response(500)).start(session)
    query = parse_qs(urlsplit(url).query)
    assert url.startswith("https://www.facebook.com/dialog/oauth?")
    assert query["client_id"] == ["app-id"] and query["config_id"] == ["config-123"]
    assert query["response_type"] == ["code"] and query["override_default_response_type"] == ["true"]
    assert query["redirect_uri"] == [REDIRECT]
    assert session.get(Setting, "ig_oauth_state").value_json == query["state"][0]


def test_finishing_exchanges_the_code_and_stores_the_shared_account(session):
    now = datetime(2026, 12, 1, 9, 0)
    seen = {}

    def handler(request):
        if request.url.path.endswith("/oauth/access_token"):
            seen["exchange"] = dict(request.url.params)
            return httpx.Response(200, json={"access_token": "SUAT-VALUE"})
        if request.url.path.endswith("/me/assigned_instagram_accounts"):
            assert request.headers["Authorization"] == "Bearer SUAT-VALUE"
            return httpx.Response(200, json={"data": [{"id": "17841", "username": "YogaYoga.yo"}]})
        raise AssertionError(request.url)

    conn = connector(handler)
    conn.start(session)
    state = session.get(Setting, "ig_oauth_state").value_json
    assert conn.finish(session, "the-code", state, now) == "17841"
    assert seen["exchange"] == {"client_id": "app-id", "client_secret": "app-secret", "code": "the-code",
                                "redirect_uri": REDIRECT}
    assert load_token(session, KEY) == "SUAT-VALUE"
    assert "SUAT-VALUE" not in session.get(Setting, TOKEN_SETTING).value_json
    assert session.get(Setting, USER_SETTING).value_json == "17841"
    assert session.get(Setting, "ig_username").value_json == "YogaYoga.yo"


def test_a_state_can_be_used_once_and_only_by_the_flow_that_started_it(session):
    now = datetime(2026, 12, 1, 9, 0)

    def handler(request):
        if request.url.path.endswith("/oauth/access_token"):
            return httpx.Response(200, json={"access_token": "t"})
        return httpx.Response(200, json={"data": [{"id": "1", "username": "a"}]})

    conn = connector(handler)
    conn.start(session)
    state = session.get(Setting, "ig_oauth_state").value_json
    with pytest.raises(TokenError, match="expired or was already used"):
        conn.finish(session, "code", "forged-state", now)
    conn.finish(session, "code", state, now)
    with pytest.raises(TokenError, match="expired or was already used"):
        conn.finish(session, "code", state, now)


def test_a_connection_that_shares_no_account_is_reported(session):
    conn = connector(lambda r: httpx.Response(200, json={"data": []}) if "assigned" in str(r.url)
                     else httpx.Response(200, json={"access_token": "t"}))
    conn.start(session)
    state = session.get(Setting, "ig_oauth_state").value_json
    with pytest.raises(TokenError, match="no Instagram account was shared"):
        conn.finish(session, "code", state, datetime(2026, 12, 1))
    assert session.get(Setting, TOKEN_SETTING) is None


def test_a_refused_code_exchange_is_reported_and_stores_nothing(session):
    conn = connector(lambda r: httpx.Response(400, json={"error": {"message": "Invalid code"}}))
    conn.start(session)
    state = session.get(Setting, "ig_oauth_state").value_json
    with pytest.raises(TokenError, match="Invalid code"):
        conn.finish(session, "bad", state, datetime(2026, 12, 1))
    assert session.get(Setting, TOKEN_SETTING) is None


def test_the_daily_check_passes_and_is_not_repeated_the_same_day(session):
    now = datetime(2026, 12, 2, 4, 0)
    store_token(session, KEY, "SUAT")
    session.add(Setting(key=USER_SETTING, value_json="17841"))
    session.add(Setting(key=CHECKED_SETTING, value_json=(now - timedelta(hours=3)).isoformat()))
    session.commit()
    calls = []
    conn = connector(lambda r: calls.append(r) or httpx.Response(200, json={"username": "a"}))
    assert conn.check_if_due(session, now) == "ok" and calls == []


def test_a_failed_daily_check_alerts_the_owner(session):
    now = datetime(2026, 12, 2, 4, 0)
    store_token(session, KEY, "SUAT")
    session.add(Setting(key=USER_SETTING, value_json="17841"))
    session.add(Setting(key=CHECKED_SETTING, value_json=(now - timedelta(days=2)).isoformat()))
    session.commit()
    conn = connector(lambda r: httpx.Response(400, json={"error": {"message": "token revoked"}}))
    assert conn.check_if_due(session, now) == "needs_attention"
    assert session.query(InboxItem).filter(InboxItem.kind == "owner_alert").count() == 1


def test_the_token_command_stores_only_the_encrypted_form(tmp_path, monkeypatch, capsys):
    import io
    import sys

    from pathlib import Path

    from social_app import set_meta_token
    from social_app.db import make_engine, make_session_factory
    from social_app.init_db import migrate

    key = base64.b64encode(KEY).decode()
    db = tmp_path / "app.db"
    migrate(str(db), Path(__file__).resolve().parents[1])
    monkeypatch.setenv("DATABASE_PATH", str(db))
    monkeypatch.setenv("TOKEN_ENC_KEY", key)
    monkeypatch.setattr(sys, "stdin", io.StringIO("EAAB-plain-token\n"))
    set_meta_token.main()
    assert "stored (encrypted)" in capsys.readouterr().out
    import sqlite3
    raw = sqlite3.connect(db).execute("select value_json from settings where key='meta_token'").fetchone()[0]
    assert "EAAB-plain-token" not in raw
    engine = make_engine(db)
    with make_session_factory(engine)() as session:
        assert load_token(session, KEY) == "EAAB-plain-token"
    engine.dispose()
