from pathlib import Path

import pytest

from social_app import server
from social_app.scheduling import (AUTO_APPROVE_JOB_ID, BACKUP_JOB_ID, COMMENTS_JOB_ID, DRAFTING_JOB_ID,
                                   DRIVE_SYNC_JOB_ID, INSTAGRAM_REFRESH_JOB_ID, PUBLISHING_JOB_ID)
from social_app.server import build_app

REQUIRED = ("OWNER_EMAIL", "INSTRUCTOR_EMAIL", "OWNER_PASSWORD_HASH", "INSTRUCTOR_PASSWORD_HASH", "SESSION_SECRET",
            "PUBLIC_BASE_URL", "IMAGE_URL_SECRET", "ANTHROPIC_API_KEY", "CLAUDE_MODEL",
            "DAILY_TOKEN_LIMIT", "FRONTEND_DIST", "BACKUP_DIR", "DATABASE_PATH",
            "PHOTO_FOLDER_ID", "CLASS_SETS_FOLDER_ID", "POST_FONT_PATH", "TOGETHERAI_API_KEY", "TOGETHERAI_MODEL",
            "TOGETHERAI_FALLBACK_MODEL")


def migrated_database(tmp_path):
    from social_app.init_db import migrate

    path = tmp_path / "app.db"
    migrate(str(path), Path(__file__).resolve().parents[1])
    return str(path)


def full_env(tmp_path, **overrides):
    frontend = tmp_path / "dist"
    frontend.mkdir(exist_ok=True)
    (frontend / "index.html").write_text("<!doctype html><title>app</title>")
    env = {name: "s" * 40 for name in REQUIRED}
    env.update({
        "DATABASE_PATH": migrated_database(tmp_path),
        "FRONTEND_DIST": str(frontend),
        "BACKUP_DIR": str(tmp_path / "backups"),
        "TOKEN_ENC_KEY": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        "DAILY_TOKEN_LIMIT": "100000",
        "DRIVE_SERVICE_ACCOUNT_FILE": str(tmp_path / "sa.json"),
    })
    env.update(overrides)
    return env


def test_the_app_refuses_to_start_without_its_required_settings(tmp_path):
    with pytest.raises(RuntimeError, match="DATABASE_PATH must be set"):
        build_app({})


def test_the_app_refuses_to_start_without_the_token_key(tmp_path):
    env = full_env(tmp_path)
    del env["TOKEN_ENC_KEY"]
    with pytest.raises(RuntimeError, match="TOKEN_ENC_KEY"):
        build_app(env)


def test_the_app_refuses_to_start_without_the_built_frontend(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "GoogleDriveClient", lambda path: None)
    monkeypatch.setattr(server.anthropic, "Anthropic", lambda api_key: None)
    env = full_env(tmp_path, FRONTEND_DIST=str(tmp_path / "nowhere"))
    with pytest.raises(RuntimeError, match="built frontend is missing"):
        build_app(env)


def test_the_scheduled_jobs_are_registered_when_the_app_starts(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "GoogleDriveClient", lambda path: None)
    monkeypatch.setattr(server.anthropic, "Anthropic", lambda api_key: None)
    app = server.make_app(full_env(tmp_path, META_APP_ID="app", META_APP_SECRET="secret", META_CONFIG_ID="config",
                                   META_GRAPH_VERSION="v27.0"))
    try:
        ids = {job.id for job in app.state.scheduler.get_jobs()}
        # No scheduled drafting: posts are drafted only when someone asks for them.
        assert ids == {PUBLISHING_JOB_ID, COMMENTS_JOB_ID, AUTO_APPROVE_JOB_ID, BACKUP_JOB_ID,
                       DRIVE_SYNC_JOB_ID, INSTAGRAM_REFRESH_JOB_ID}
        assert DRAFTING_JOB_ID not in ids
    finally:
        app.state.scheduler.shutdown(wait=False)


def test_the_app_refuses_to_start_on_an_unmigrated_database(tmp_path, monkeypatch):
    from social_app.init_db import DatabaseNotMigrated

    monkeypatch.setattr(server, "GoogleDriveClient", lambda path: None)
    monkeypatch.setattr(server.anthropic, "Anthropic", lambda api_key: None)
    env = full_env(tmp_path, DATABASE_PATH=str(tmp_path / "empty.db"))
    with pytest.raises(DatabaseNotMigrated, match="expected"):
        server.make_app(env)
