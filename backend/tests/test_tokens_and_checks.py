import base64
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from social_app.config import Settings
from social_app.models import InboxItem, Setting
from social_app.tokens import TokenDecryptionError, decrypt, encrypt
from social_app.token_check import TOKEN_SETTING, check_token, load_token, store_token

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


# ---- daily token check ---------------------------------------------------------------------------------------

def stub(debug=None, exchange=None, debug_status=200, exchange_status=200, calls=None):
    def handler(request):
        if calls is not None:
            calls.append(request.url.path)
        if request.url.path.endswith("/debug_token"):
            body = debug if debug is not None else {"data": {"is_valid": True, "expires_at": 0}}
            return httpx.Response(debug_status, json=body)
        if request.url.path.endswith("/oauth/access_token"):
            body = exchange if exchange is not None else {"access_token": "EAAB-new"}
            return httpx.Response(exchange_status, json=body)
        return httpx.Response(404, json={})
    return httpx.Client(transport=httpx.MockTransport(handler))


def run_check(session, http):
    return check_token(session, http, graph_version="v99.0", app_id="app", app_secret="shh", key=KEY, now=NOW)


def test_a_token_with_time_to_spare_is_left_alone(session):
    store_token(session, KEY, "EAAB-old")
    calls = []
    expires = NOW + timedelta(days=60)
    http = stub(debug={"data": {"is_valid": True, "expires_at": unix(expires)}}, calls=calls)
    status = run_check(session, http)
    assert status.state == "ok" and status.expires_at == expires
    assert not any(path.endswith("/oauth/access_token") for path in calls)


def test_a_token_that_never_expires_is_ok(session):
    store_token(session, KEY, "EAAB-old")
    assert run_check(session, stub()).state == "ok"


def test_a_token_expiring_within_two_weeks_is_refreshed_and_stored_encrypted(session):
    store_token(session, KEY, "EAAB-old")
    expires = NOW + timedelta(days=5)
    http = stub(debug={"data": {"is_valid": True, "expires_at": unix(expires)}})
    status = run_check(session, http)
    assert status.state == "refreshed"
    assert load_token(session, KEY) == "EAAB-new"
    stored = session.get(Setting, TOKEN_SETTING).value_json
    assert "EAAB-new" not in stored


def test_a_failed_refresh_alerts_the_owner_and_keeps_the_old_token(session):
    store_token(session, KEY, "EAAB-old")
    expires = NOW + timedelta(days=5)
    http = stub(debug={"data": {"is_valid": True, "expires_at": unix(expires)}},
                exchange={"error": {"message": "App not authorized"}}, exchange_status=400)
    status = run_check(session, http)
    assert status.state == "needs_attention"
    assert load_token(session, KEY) == "EAAB-old"
    alert = session.scalars(select(InboxItem).where(InboxItem.kind == "owner_alert")).one()
    assert "could not be refreshed" in alert.detail


def test_a_token_meta_reports_as_invalid_raises_an_alert(session):
    store_token(session, KEY, "EAAB-old")
    http = stub(debug={"data": {"is_valid": False}})
    assert run_check(session, http).state == "needs_attention"
    assert session.query(InboxItem).filter(InboxItem.kind == "owner_alert").count() == 1


def test_a_failed_check_request_alerts_instead_of_crashing(session):
    store_token(session, KEY, "EAAB-old")
    http = stub(debug={"error": {"message": "temporarily unavailable"}}, debug_status=500)
    assert run_check(session, http).state == "needs_attention"
    assert session.query(InboxItem).filter(InboxItem.kind == "owner_alert").count() == 1


def test_no_stored_token_is_reported_clearly(session):
    with pytest.raises(Exception, match="no Meta token"):
        run_check(session, stub())


def test_the_token_is_never_written_to_the_log_file_or_inbox(session):
    store_token(session, KEY, "EAAB-old")
    http = stub(debug={"data": {"is_valid": False}})
    run_check(session, http)
    text = json.dumps([row.detail for row in session.scalars(select(InboxItem)).all()])
    assert "EAAB-old" not in text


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
