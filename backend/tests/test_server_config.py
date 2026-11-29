import pytest

from social_app.server import build_app


def test_the_app_refuses_to_start_without_its_required_settings(tmp_path):
    with pytest.raises(RuntimeError, match="DATABASE_PATH must be set"):
        build_app({})


def test_the_app_refuses_to_start_without_the_token_key(tmp_path):
    env = {name: "x" for name in ("DATABASE_PATH", "OWNER_EMAIL", "INSTRUCTOR_EMAIL", "GOOGLE_CLIENT_ID",
                                  "GOOGLE_CLIENT_SECRET", "SESSION_SECRET", "PUBLIC_BASE_URL", "IMAGE_URL_SECRET",
                                  "DRIVE_SERVICE_ACCOUNT_FILE", "ANTHROPIC_API_KEY", "CLAUDE_MODEL",
                                  "DAILY_TOKEN_LIMIT", "REDIRECT_URI")}
    env["DATABASE_PATH"] = str(tmp_path / "app.db")
    env["IMAGE_URL_SECRET"] = "s" * 40
    with pytest.raises(RuntimeError, match="TOKEN_ENC_KEY"):
        build_app(env)


def test_the_scheduled_jobs_are_registered_when_the_app_starts(tmp_path, monkeypatch):
    from social_app import server
    from social_app.scheduling import AUTO_APPROVE_JOB_ID, COMMENTS_JOB_ID, DRAFTING_JOB_ID, PUBLISHING_JOB_ID

    monkeypatch.setattr(server, "GoogleDriveClient", lambda path: None)
    monkeypatch.setattr(server.anthropic, "Anthropic", lambda api_key: None)
    env = {name: "s" * 40 for name in ("OWNER_EMAIL", "INSTRUCTOR_EMAIL", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET",
                                       "SESSION_SECRET", "PUBLIC_BASE_URL", "IMAGE_URL_SECRET",
                                       "DRIVE_SERVICE_ACCOUNT_FILE", "ANTHROPIC_API_KEY", "CLAUDE_MODEL",
                                       "REDIRECT_URI")}
    env.update({
        "DATABASE_PATH": str(tmp_path / "app.db"),
        "TOKEN_ENC_KEY": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        "DAILY_TOKEN_LIMIT": "100000",
    })
    app = server.make_app(env)
    try:
        ids = {job.id for job in app.state.scheduler.get_jobs()}
        assert ids == {DRAFTING_JOB_ID, PUBLISHING_JOB_ID, COMMENTS_JOB_ID, AUTO_APPROVE_JOB_ID}
    finally:
        app.state.scheduler.shutdown(wait=False)
