import os
from collections.abc import Mapping
from pathlib import Path

import anthropic
import httpx
from sqlalchemy.orm import Session

from . import auth
from .api import AppDeps, Jobs, create_app
from .claude import AnthropicMessages, Claude
from .comments import run_triage
from .config import Settings
from .db import make_engine, make_session_factory, utcnow
from .models import Setting
from .init_db import assert_at_head
from .drafting import draft_month, next_month
from .drive import GoogleDriveClient
from .instagram_connect import InstagramConnector
from .meta import MetaClient
from .publishing import run_publishing
from .review import auto_approve
from .signed_urls import make_post_image_url_for, make_video_url_for
from .together import TogetherClient
from .token_check import load_token


def _required(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} must be set")
    return value


def _paused(session: Session) -> bool:
    row = session.get(Setting, "posting_paused")
    return bool(row and row.value_json)


def build_app(env: Mapping[str, str] | None = None):
    """The production application, configured entirely from the environment. Missing required settings stop
    the app from starting; nothing falls back to a default that could publish or sign someone in by mistake."""
    e = os.environ if env is None else env
    settings = Settings.from_env(e)
    for name in ("DATABASE_PATH", "OWNER_EMAIL", "INSTRUCTOR_EMAIL", "OWNER_PASSWORD_HASH",
                 "INSTRUCTOR_PASSWORD_HASH", "SESSION_SECRET", "PUBLIC_BASE_URL", "IMAGE_URL_SECRET",
                 "ANTHROPIC_API_KEY", "CLAUDE_MODEL", "DAILY_TOKEN_LIMIT", "FRONTEND_DIST", "BACKUP_DIR",
                 "PHOTO_FOLDER_ID", "CLASS_SETS_FOLDER_ID", "POST_FONT_PATH", "TOGETHERAI_API_KEY", "TOGETHERAI_MODEL",
                 "TOGETHERAI_FALLBACK_MODEL"):
        _required(e, name)
    if settings.token_key is None:
        raise RuntimeError("TOKEN_ENC_KEY must be set")

    assert_at_head(e["DATABASE_PATH"])
    engine = make_engine(e["DATABASE_PATH"])
    factory = make_session_factory(engine)

    http = httpx.Client(timeout=30)
    accounts = auth.Accounts(e["OWNER_EMAIL"], e["OWNER_PASSWORD_HASH"], e["INSTRUCTOR_EMAIL"], e["INSTRUCTOR_PASSWORD_HASH"])
    codec = auth.SessionCodec(e["SESSION_SECRET"])
    from .media_store import MediaFiles

    upload_dir = str(Path(e["DATABASE_PATH"]).parent / "uploads")
    drive = MediaFiles(GoogleDriveClient(e.get("DRIVE_SERVICE_ACCOUNT_FILE") or None), upload_dir)
    claude = Claude(AnthropicMessages(anthropic.Anthropic(api_key=e["ANTHROPIC_API_KEY"])), factory,
                    model=e["CLAUDE_MODEL"], daily_token_limit=int(e["DAILY_TOKEN_LIMIT"]))
    together = TogetherClient(httpx.Client(timeout=60), e["TOGETHERAI_API_KEY"],
                              [e["TOGETHERAI_MODEL"], e["TOGETHERAI_FALLBACK_MODEL"]], factory,
                              daily_token_limit=int(e["DAILY_TOKEN_LIMIT"]))
    instagram = None
    if e.get("META_APP_ID") and e.get("META_APP_SECRET") and e.get("META_CONFIG_ID") and e.get("META_GRAPH_VERSION"):
        instagram = InstagramConnector(http, e["META_APP_ID"], e["META_APP_SECRET"], e["META_CONFIG_ID"],
                                       e["META_GRAPH_VERSION"],
                                       f"{e['PUBLIC_BASE_URL'].rstrip('/')}/api/instagram/callback", settings.token_key)
    image_url_for = make_post_image_url_for(e["PUBLIC_BASE_URL"], e["IMAGE_URL_SECRET"].encode(), utcnow)
    video_url_for = make_video_url_for(e["PUBLIC_BASE_URL"], e["IMAGE_URL_SECRET"].encode(), utcnow)

    def audio_search(query: str) -> list[dict]:
        with factory() as session:
            return _instagram_client(session).search_audio(query)

    def run_draft(year: int, month: int):
        with factory() as session:
            return draft_month(session, claude, year, month)

    def run_publish():
        with factory() as session:
            if settings.live_publishing:
                client = _instagram_client(session)
                dry_run = False
            else:
                client = _NoPlatform()
                dry_run = True
            report = run_publishing(session, client, image_url_for, utcnow(), dry_run=dry_run,
                                    video_url_for=video_url_for)
            return report.__dict__

    def run_search(session, intention: str, n: int):
        from .class_sets import search

        return search(session, claude, intention, n)

    def run_sync():
        from .drive_sync import sync

        with factory() as session:
            report = sync(session, drive, claude, e["PHOTO_FOLDER_ID"], e["CLASS_SETS_FOLDER_ID"], together=together)
            return report.__dict__

    def run_learn():
        from .style_learning import learn_style

        with factory() as session:
            client = _instagram_client(session)
            posts = client.list_media(40)
            learned = learn_style(session, http, claude, together, posts, utcnow())
            from .style_learning import score_styles

            fit = score_styles(session, together, drive)
            return {"posts_read": learned["posts_read"], "photos_read": learned["photos_read"],
                    "photos_scored_for_style": fit["scored"], "style_failures": fit["failed"]}

    def run_comments():
        with factory() as session:
            if not settings.live_publishing:
                return {"skipped": "live publishing is off; comments are not fetched"}
            client = _instagram_client(session)
            return run_triage(session, client, utcnow(), paused=_paused(session))

    def _instagram_client(session: Session) -> MetaClient:
        row = session.get(Setting, "ig_user_id")
        if row is None:
            raise RuntimeError("the Instagram account is not connected; connect it in the app first")
        token = load_token(session, settings.token_key)
        if not e.get("META_GRAPH_VERSION"):
            raise RuntimeError("META_GRAPH_VERSION must be set to publish to Instagram")
        return MetaClient(http, graph_version=e["META_GRAPH_VERSION"], token=token, ig_user_id=str(row.value_json))

    deps = AppDeps(
        session_factory=factory,
        accounts=accounts,
        codec=codec,
        drive=drive,
        upload_dir=upload_dir,
        image_url_secret=e["IMAGE_URL_SECRET"].encode(),
        jobs=Jobs(draft=run_draft, publish=run_publish, comments=run_comments, sync=run_sync, learn=run_learn),
        search=run_search,
        instagram=instagram,
        claude=claude,
        font_path=e["POST_FONT_PATH"],
        audio_search=audio_search,
        clock=utcnow,
        frontend_dir=Path(e["FRONTEND_DIST"]),
    )
    app = create_app(deps)
    app.state.deps = deps
    app.state.instagram = instagram
    app.state.database_path = Path(e["DATABASE_PATH"])
    app.state.backup_dir = Path(e["BACKUP_DIR"])
    return app


class _NoPlatform:
    """Handed to the publisher in dry-run mode, which never calls it."""

    def publish(self, platform, caption, image_url):
        raise RuntimeError("dry-run must not call the platform")


def make_app(env: Mapping[str, str] | None = None):
    """The uvicorn entry point. Runs one process with the scheduled jobs; more than one worker would run every
    job more than once."""
    from apscheduler.schedulers.background import BackgroundScheduler

    from .scheduling import (PACIFIC, add_auto_approve_job, add_backup_job, add_comments_job,
                             add_drive_sync_job, add_instagram_refresh_job, add_publishing_job)

    app = build_app(env)
    deps = app.state.deps
    scheduler = BackgroundScheduler(timezone=PACIFIC)
    add_publishing_job(scheduler, deps.jobs.publish)
    add_comments_job(scheduler, deps.jobs.comments)
    add_drive_sync_job(scheduler, deps.jobs.sync)
    if app.state.instagram is not None:
        add_instagram_refresh_job(scheduler, lambda: _instagram_check(app.state.instagram, deps.session_factory))
    add_auto_approve_job(scheduler, lambda: _auto_approve(deps.session_factory))
    add_backup_job(scheduler, lambda: _backup(app.state.database_path, app.state.backup_dir))
    scheduler.start()
    app.state.scheduler = scheduler
    if deps.drive is not None:
        import threading

        from .photos import warm_thumbnails

        threading.Thread(target=warm_thumbnails, args=(deps.session_factory, deps.drive),
                         name="thumbnail-warmup", daemon=True).start()
    return app


def _instagram_check(connector, session_factory) -> None:
    with session_factory() as session:
        connector.check_if_due(session, utcnow())


def _backup(database_path: Path, backup_dir: Path) -> None:
    from .backup import run_backup

    run_backup(database_path, backup_dir, utcnow())


def _auto_approve(session_factory) -> None:
    with session_factory() as session:
        auto_approve(session, utcnow())

