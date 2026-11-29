import csv
import io
from pathlib import Path
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from datetime import timedelta

from fastapi import Cookie, Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from . import auth, review
from .claude import tokens_used_since
from .drafting import DraftRejected, MissingSetting, next_month
from .media_server import build_router
from .db import utcnow
from .models import AuditEntry, InboxItem, Media, Post, Setting
from .posts import IllegalTransition


@dataclass
class Jobs:
    draft: Callable[[int, int], Any]
    publish: Callable[[], Any]
    comments: Callable[[], Any]


@dataclass
class AppDeps:
    session_factory: sessionmaker
    codec: auth.SessionCodec
    oauth: auth.GoogleOAuth | None
    owner_email: str
    instructor_email: str
    drive: Any
    image_url_secret: bytes | None
    jobs: Jobs
    clock: Callable[[], datetime] = utcnow
    frontend_dir: Path | None = None


class PostEdit(BaseModel):
    caption: str = Field(min_length=1, max_length=2200)
    hashtags: list[str] = Field(default_factory=list, max_length=10)


class PostMedia(BaseModel):
    media_ids: list[int] = Field(min_length=1)


class MonthBody(BaseModel):
    month: str = Field(pattern=r"^\d{4}-\d{2}$")


class ReleaseBody(BaseModel):
    released: bool


class SettingsBody(BaseModel):
    voice_guide: str | None = None
    posting_paused: bool | None = None
    auto_approve_days: int | None = Field(default=None, ge=1, le=60)


class DraftBody(BaseModel):
    year: int | None = None
    month: int | None = Field(default=None, ge=1, le=12)


def _post_view(post: Post) -> dict[str, Any]:
    return {
        "id": post.id, "status": post.status, "platforms": post.platforms,
        "scheduled_at": post.scheduled_at.isoformat() if post.scheduled_at else None,
        "caption": post.caption, "hashtags": post.hashtags, "media_ids": post.media_ids,
        "flag_reason": post.flag_reason, "batch": post.source_refs.get("batch"),
        "post_type": post.source_refs.get("post_type"), "class_date": post.source_refs.get("class_date"),
        "error": post.error,
    }


def _paused(session: Session) -> bool:
    row = session.get(Setting, "posting_paused")
    return bool(row and row.value_json)


def create_app(deps: AppDeps) -> FastAPI:
    app = FastAPI(title="social-app", docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(build_router(deps.session_factory, deps.drive, deps.image_url_secret, deps.clock))

    def session_scope():
        with deps.session_factory() as session:
            yield session

    def user_from(session_token: str | None):
        return auth.current_user_from(deps.codec, session_token, deps.clock())

    def get_user(session_token: str | None = Cookie(default=None, alias=auth.SESSION_COOKIE)):
        return user_from(session_token)

    def owner(session_token: str | None = Cookie(default=None, alias=auth.SESSION_COOKIE)):
        return auth.require_owner(user_from(session_token))

    @app.get("/auth/google/login")
    def login():
        if deps.oauth is None:
            raise HTTPException(status_code=503, detail="sign-in is not configured")
        state = auth.new_state()
        redirect = RedirectResponse(deps.oauth.authorization_url(state), status_code=302)
        redirect.set_cookie(auth.STATE_COOKIE, state, httponly=True, secure=True, samesite="lax", max_age=600)
        return redirect

    @app.get("/auth/google/callback")
    def callback(code: str, state: str, oauth_state: str | None = Cookie(default=None, alias=auth.STATE_COOKIE)):
        if deps.oauth is None:
            raise HTTPException(status_code=503, detail="sign-in is not configured")
        if not oauth_state or oauth_state != state:
            raise HTTPException(status_code=400, detail="sign-in state did not match; try again")
        email = deps.oauth.email_from_code(code)
        roles = auth.allowed_roles(deps.owner_email, deps.instructor_email)
        if email not in roles:
            raise HTTPException(status_code=403, detail="this Google account is not allowed to use the app")
        user = auth.User(email=email, role=roles[email])
        redirect = RedirectResponse("/", status_code=302)
        auth.set_session(redirect, deps.codec, user, deps.clock())
        redirect.delete_cookie(auth.STATE_COOKIE, path="/")
        return redirect

    @app.post("/auth/logout")
    def logout():
        response = PlainTextResponse("signed out")
        auth.clear_session(response)
        return response

    @app.get("/api/me")
    def me(user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        return {"email": user.email, "role": user.role, "posting_paused": _paused(session)}

    @app.get("/api/posts")
    def list_posts(month: str, user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        posts = session.scalars(select(Post).where(Post.source_refs["batch"].as_string() == month)
                                .order_by(Post.scheduled_at, Post.id)).all()
        return [_post_view(p) for p in posts]

    @app.post("/api/posts/approve-month")
    def approve_month(body: MonthBody, user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        return {"approved": review.approve_month(session, body.month, user.role)}

    def post_or_404(session: Session, post_id: int) -> Post:
        post = session.get(Post, post_id)
        if post is None:
            raise HTTPException(status_code=404, detail="post not found")
        return post

    @app.post("/api/posts/{post_id}/approve")
    def approve_post(post_id: int, user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        post = post_or_404(session, post_id)
        try:
            review.approve(session, post, user.role)
        except (review.ReviewError, IllegalTransition) as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        return _post_view(post)

    @app.post("/api/posts/{post_id}/skip")
    def skip_post(post_id: int, user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        post = post_or_404(session, post_id)
        try:
            review.skip(session, post, user.role)
        except IllegalTransition as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        return _post_view(post)

    @app.patch("/api/posts/{post_id}")
    def edit_post(post_id: int, body: PostEdit, user: auth.User = Depends(get_user),
                  session: Session = Depends(session_scope)):
        post = post_or_404(session, post_id)
        try:
            review.edit(session, post, body.caption, body.hashtags, user.role)
        except (review.ReviewError, IllegalTransition) as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        return _post_view(post)

    @app.put("/api/posts/{post_id}/media")
    def swap_post_media(post_id: int, body: PostMedia, user: auth.User = Depends(get_user),
                        session: Session = Depends(session_scope)):
        post = post_or_404(session, post_id)
        try:
            review.swap_media(session, post, body.media_ids, user.role)
        except (review.ReviewError, IllegalTransition) as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        return _post_view(post)

    @app.get("/api/media")
    def list_media(user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        rows = session.scalars(select(Media).order_by(Media.id)).all()
        return [{"id": m.id, "score": m.score, "people_present": m.people_present,
                 "has_release": m.has_release, "notes": m.notes, "width": m.width, "height": m.height}
                for m in rows]

    @app.post("/api/media/{media_id}/release")
    def release_media(media_id: int, body: ReleaseBody, user: auth.User = Depends(get_user),
                      session: Session = Depends(session_scope)):
        media = session.get(Media, media_id)
        if media is None:
            raise HTTPException(status_code=404, detail="photo not found")
        review.set_release(session, media, body.released, user.role)
        return {"id": media.id, "has_release": media.has_release}

    @app.get("/api/inbox")
    def inbox(user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        items = session.scalars(select(InboxItem).where(InboxItem.resolved_at.is_(None))
                                .order_by(InboxItem.created_at)).all()
        return [{"id": i.id, "kind": i.kind, "source_ref": i.source_ref, "detail": i.detail,
                 "created_at": i.created_at.isoformat()} for i in items]

    @app.post("/api/inbox/{item_id}/resolve")
    def resolve(item_id: int, user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        item = session.get(InboxItem, item_id)
        if item is None:
            raise HTTPException(status_code=404, detail="inbox item not found")
        item.resolved_at = deps.clock()
        session.add(AuditEntry(actor=user.role, action="resolve_inbox", target=f"inbox:{item.id}"))
        session.commit()
        return {"id": item.id, "resolved": True}

    @app.get("/api/settings")
    def get_settings(user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        voice = session.get(Setting, "voice_guide")
        return {"voice_guide": voice.value_json if voice else "",
                "posting_paused": _paused(session),
                "auto_approve_days": review.auto_approve_days(session)}

    @app.put("/api/settings")
    def put_settings(body: SettingsBody, user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        if body.posting_paused is not None:
            _set(session, "posting_paused", body.posting_paused)
            session.add(AuditEntry(actor=user.role, action="pause" if body.posting_paused else "resume"))
        if body.voice_guide is not None:
            _set(session, "voice_guide", body.voice_guide)
        if body.auto_approve_days is not None:
            if user.role != "owner":
                raise HTTPException(status_code=403, detail="owner only")
            _set(session, "auto_approve_days", body.auto_approve_days)
        session.commit()
        return get_settings(user, session)

    @app.get("/api/health")
    def health(user: auth.User = Depends(owner), session: Session = Depends(session_scope)):
        now = deps.clock()
        start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        day_ago = now - timedelta(hours=24)
        last_publish = session.scalars(select(AuditEntry.created_at).where(
            AuditEntry.action.in_(["publish", "dry_run_publish"])).order_by(AuditEntry.created_at.desc())).first()
        errors = session.query(AuditEntry).filter(AuditEntry.action.in_(["publish_failed", "owner_alert"]),
                                                  AuditEntry.created_at >= day_ago).count()
        return {
            "posting_paused": _paused(session),
            "last_publish_run": last_publish.isoformat() if last_publish else None,
            "open_inbox_items": session.query(InboxItem).filter(InboxItem.resolved_at.is_(None)).count(),
            "claude_tokens_today": tokens_used_since(session, start_of_day),
            "errors_last_24h": errors,
        }

    @app.post("/api/jobs/draft")
    def run_draft(body: DraftBody, user: auth.User = Depends(owner), session: Session = Depends(session_scope)):
        year, month = (body.year, body.month) if body.year and body.month else next_month(deps.clock().date())
        try:
            outcome = deps.jobs.draft(year, month)
        except (DraftRejected, MissingSetting, RuntimeError) as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        return {"batch": outcome.batch, "created": outcome.created, "flagged": outcome.flagged,
                "already_drafted": outcome.already_drafted}

    @app.post("/api/jobs/publish")
    def run_publish(user: auth.User = Depends(owner), session: Session = Depends(session_scope)):
        if _paused(session):
            raise HTTPException(status_code=409, detail="posting is paused; resume it first")
        return deps.jobs.publish()

    @app.post("/api/jobs/comments")
    def run_comments(user: auth.User = Depends(owner)):
        return deps.jobs.comments()

    @app.get("/api/audit.csv")
    def audit_csv(user: auth.User = Depends(owner), session: Session = Depends(session_scope)):
        rows = session.scalars(select(AuditEntry).order_by(AuditEntry.id)).all()
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["id", "created_at", "actor", "action", "target", "detail"])
        for row in rows:
            writer.writerow([row.id, row.created_at.isoformat(), row.actor, row.action, row.target or "",
                             repr(row.detail_json)])
        return Response(buffer.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename=audit-log.csv"})

    if deps.frontend_dir is not None:
        if not (deps.frontend_dir / "index.html").is_file():
            raise RuntimeError(f"the built frontend is missing at {deps.frontend_dir}; run npm run build")
        assets = deps.frontend_dir / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith(("api/", "auth/", "media/")):
                raise HTTPException(status_code=404)
            return FileResponse(deps.frontend_dir / "index.html", headers={"Cache-Control": "no-store"})

    return app


def _set(session: Session, key: str, value: Any) -> None:
    row = session.get(Setting, key)
    if row is None:
        session.add(Setting(key=key, value_json=value))
    else:
        row.value_json = value


