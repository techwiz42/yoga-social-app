import math
import threading
import time
from collections import OrderedDict
import csv
import io
from pathlib import Path
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
import logging
from typing import Any

from datetime import timedelta

from fastapi import File, UploadFile, Cookie, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, object_session, sessionmaker

from . import auth, review

log = logging.getLogger(__name__)
from .claude import tokens_used_since
from .class_sets import SearchError
from .drafting import DraftRejected, MissingSetting, next_month
from .media_server import build_router
from .db import utcnow
from .drive import GOOGLE_DOC_MIME
from .models import AuditEntry, ClassSet, InboxItem, Media, Post, Setting
from .posts import IllegalTransition


@dataclass
class Jobs:
    draft: Callable[[int, int], Any]
    publish: Callable[[], Any]
    comments: Callable[[], Any]
    sync: Callable[[], Any] | None = None
    learn: Callable[[], Any] | None = None


@dataclass
class AppDeps:
    session_factory: sessionmaker
    accounts: auth.Accounts
    codec: auth.SessionCodec
    drive: Any
    image_url_secret: bytes | None
    jobs: Jobs
    search: Callable[..., Any] = None
    instagram: Any = None
    claude: Any = None
    font_path: str = ""
    upload_dir: str = ""
    audio_search: Any = None
    clock: Callable[[], datetime] = utcnow
    frontend_dir: Path | None = None


class LoginBody(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=200)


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


class SearchBody(BaseModel):
    intention: str = Field(min_length=1, max_length=500)
    n: int = Field(default=5, ge=1, le=50)


class ClassPostBody(BaseModel):
    class_set_ids: list[int] = Field(min_length=1, max_length=6)
    media_id: int
    date: str = Field(default="", pattern=r"^(\d{4}-\d{2}-\d{2})?$")
    time: str = Field(default="", pattern=r"^(\d{2}:\d{2})?$")


class SinglePostBody(BaseModel):
    media_id: int
    caption: str = Field(min_length=1, max_length=2200)
    hashtags: list[str] = Field(default_factory=list, max_length=10)
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    time: str = Field(pattern=r"^\d{2}:\d{2}$")


class TextPostBody(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    media_id: int
    date: str = Field(default="", pattern=r"^(\d{4}-\d{2}-\d{2})?$")
    time: str = Field(default="", pattern=r"^(\d{2}:\d{2})?$")


class DraftBody(BaseModel):
    year: int | None = None
    month: int | None = Field(default=None, ge=1, le=12)


MAX_REEL_SECONDS = 60


def reel_seconds(track_seconds: int | None) -> int:
    """The Reel's length for a track: the track's own length, never over the 60-second limit, never under 3 seconds."""
    if not track_seconds:
        return 10
    return max(3, min(MAX_REEL_SECONDS, track_seconds))


def _event_time(date_text: str, time_text: str):
    """The event's date and time, or None when no time is given: then no event date or time goes on the post."""
    from datetime import datetime as _datetime

    if not time_text:
        return None
    try:
        return _datetime.fromisoformat(f"{date_text}T{time_text}")
    except ValueError:
        raise HTTPException(status_code=400, detail="date or time is not valid")


def _post_view(post: Post) -> dict[str, Any]:
    # The kind of each attached media item, hidden ones included: a reel is hidden from the library
    # but still belongs to its post, and the review card needs to know what to show.
    session = object_session(post)
    media_kinds: dict[str, str] = {}
    if session is not None and post.media_ids:
        for media in session.scalars(select(Media).where(Media.id.in_(post.media_ids))).all():
            media_kinds[str(media.id)] = media.kind
    return {
        "media_kinds": media_kinds,
        "id": post.id, "status": post.status, "platforms": post.platforms,
        "scheduled_at": post.scheduled_at.isoformat() if post.scheduled_at else None,
        "caption": post.caption, "hashtags": post.hashtags, "media_ids": post.media_ids,
        "flag_reason": post.flag_reason, "batch": post.source_refs.get("batch"),
        "post_type": post.source_refs.get("post_type"), "class_date": post.source_refs.get("class_date"),
        "error": post.error,
        "voiceover": post.source_refs.get("voiceover"),
        "reel_from_photo": bool(post.source_refs.get("reel_from_photo")),
        "audio_title": post.source_refs.get("audio_title"),
        "audio_preview_url": post.source_refs.get("audio_preview_url"),
    }


def _paused(session: Session) -> bool:
    row = session.get(Setting, "posting_paused")
    return bool(row and row.value_json)


class _RenderedImages:
    """A small cache of rendered post images, so the review screens do not wait on Drive and rendering each time."""

    def __init__(self, size: int = 64):
        self._size = size
        self._items: "OrderedDict[tuple, bytes]" = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
                return self._items[key]
        return None

    def put(self, key, value: bytes) -> None:
        with self._lock:
            self._items[key] = value
            self._items.move_to_end(key)
            while len(self._items) > self._size:
                self._items.popitem(last=False)


_post_images = _RenderedImages()


# Install files served from the site root (see frontend/public).
PWA_ROOT_FILES = frozenset({"manifest.webmanifest", "sw.js"})


def create_app(deps: AppDeps) -> FastAPI:
    app = FastAPI(title="social-app", docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(build_router(deps.session_factory, deps.drive, deps.image_url_secret, deps.clock,
                                    font_path=deps.font_path, upload_dir=deps.upload_dir))

    def session_scope():
        with deps.session_factory() as session:
            yield session

    def get_user(session: str | None = Cookie(default=None, alias=auth.SESSION_COOKIE)) -> auth.User:
        user = deps.codec.read(session)
        if user is None:
            raise HTTPException(status_code=401, detail="sign in required")
        return user

    @app.post("/api/login")
    def login(body: LoginBody, response: Response):
        user = deps.accounts.verify(body.email, body.password)
        if user is None:
            raise HTTPException(status_code=401, detail="that email and password do not match")
        response.set_cookie(auth.SESSION_COOKIE, deps.codec.issue(user, deps.clock()), httponly=True, secure=True,
                            samesite="strict", max_age=auth.SESSION_LIFETIME_SECONDS, path="/")
        return {"email": user.email, "role": user.role}

    @app.post("/api/logout")
    def logout(response: Response):
        response.delete_cookie(auth.SESSION_COOKIE, path="/", httponly=True, secure=True, samesite="strict")
        return {"signed_out": True}

    def owner(user: auth.User = Depends(get_user)) -> auth.User:
        return auth.require_owner(user)

    @app.middleware("http")
    async def require_client_header(request: Request, call_next):
        # Browsers send cached Basic credentials even on cross-site form posts. A custom header cannot be set by a
        # form, and a cross-site fetch with it needs a CORS preflight that this app does not allow.
        if request.url.path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS"):
            if request.headers.get(auth.CLIENT_HEADER) != "1":
                return Response(status_code=403, content="missing client header")
        return await call_next(request)

    @app.get("/privacy", response_class=HTMLResponse, include_in_schema=False)
    def privacy_page():
        from .legal import page

        return HTMLResponse(page("privacy"))

    @app.get("/terms", response_class=HTMLResponse, include_in_schema=False)
    def terms_page():
        from .legal import page

        return HTMLResponse(page("terms"))

    @app.get("/api/me")
    def me(user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        return {"email": user.email, "role": user.role, "posting_paused": _paused(session)}

    @app.get("/api/posts")
    def list_posts(month: str, user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        posts = session.scalars(select(Post).where(Post.source_refs["batch"].as_string() == month,
                                                   Post.hidden.is_(False))
                                .order_by(Post.scheduled_at, Post.id)).all()
        return [_post_view(p) for p in posts]

    @app.post("/api/posts/delete-waiting")
    def delete_waiting(body: MonthBody, user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        return {"deleted": review.delete_waiting(session, body.month, user.role)}

    @app.delete("/api/posts/{post_id}")
    def delete_post(post_id: int, user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        post = post_or_404(session, post_id)
        try:
            review.delete_post(session, post, user.role)
        except review.ReviewError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        return {"id": post_id, "deleted": True}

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

    class PublishDateBody(BaseModel):
        date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
        time: str = Field(pattern=r"^\d{2}:\d{2}$")

    @app.put("/api/posts/{post_id}/publish-date")
    def set_publish_date_route(post_id: int, body: PublishDateBody, user: auth.User = Depends(get_user),
                               session: Session = Depends(session_scope)):
        """When the post goes out. The date of the class is kept separately."""
        from datetime import datetime as _datetime

        from .class_posts import set_publish_date
        from .review import ReviewError

        post = post_or_404(session, post_id)
        try:
            when = _datetime.fromisoformat(f"{body.date}T{body.time}")
        except ValueError:
            raise HTTPException(status_code=400, detail="date or time is not valid")
        try:
            set_publish_date(session, post, when, user.role)
        except ReviewError as exc:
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
        rows = session.scalars(select(Media).where(Media.hidden.is_(False)).order_by(Media.id)).all()
        return [{"id": m.id, "score": m.score, "people_present": m.people_present,
                 "has_release": m.has_release, "style_fit": m.style_fit, "notes": m.notes, "width": m.width, "height": m.height,
                 "kind": m.kind}
                for m in rows]

    @app.post("/api/media/{media_id}/release")
    def release_media(media_id: int, body: ReleaseBody, user: auth.User = Depends(get_user),
                      session: Session = Depends(session_scope)):
        media = session.get(Media, media_id)
        if media is None:
            raise HTTPException(status_code=404, detail="photo not found")
        review.set_release(session, media, body.released, user.role)
        return {"id": media.id, "has_release": media.has_release}

    @app.post("/api/class-sets/search")
    def search_class_sets(body: SearchBody, user: auth.User = Depends(get_user),
                          session: Session = Depends(session_scope)):
        if deps.search is None:
            raise HTTPException(status_code=503, detail="class set search is not configured")
        try:
            hits = deps.search(session, body.intention, body.n)
        except SearchError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        for h in hits:
            session.add(AuditEntry(actor=user.role, action="search_class_sets", target=f"class_set:{h.class_set_id}",
                                   detail_json={"n": body.n}))
        session.commit()
        return [{"id": h.class_set_id, "title": h.title, "reason": h.reason,
                 "link": f"/api/class-sets/{h.class_set_id}/file"} for h in hits]

    @app.get("/api/class-sets/{class_set_id}/file")
    def class_set_file(class_set_id: int, user: auth.User = Depends(get_user),
                       session: Session = Depends(session_scope)):
        """The class set itself, read from Drive by the app with its own access. The signed-in user is the one who
        is checked, so no Drive account of the viewer's is needed."""
        if deps.drive is None:
            raise HTTPException(status_code=503, detail="Drive is not configured")
        row = session.get(ClassSet, class_set_id)
        if row is None:
            raise HTTPException(status_code=404, detail="class set not found")
        meta = deps.drive.describe(row.drive_file_id)
        if meta["mimeType"] == GOOGLE_DOC_MIME:
            content, media, filename = deps.drive.export_pdf(row.drive_file_id), "application/pdf", f"{row.title}.pdf"
        else:
            content, media, filename = deps.drive.download(row.drive_file_id), meta["mimeType"], meta["name"]
        session.add(AuditEntry(actor=user.role, action="view_class_set", target=f"class_set:{row.id}"))
        session.commit()
        return Response(content=content, media_type=media,
                        headers={"Content-Disposition": f'inline; filename="{filename}"',
                                 "Cache-Control": "private, no-store"})

    @app.post("/api/photos/search")
    def search_photos_route(body: SearchBody, user: auth.User = Depends(get_user),
                            session: Session = Depends(session_scope)):
        from .photo_search import search_photos

        if deps.claude is None:
            raise HTTPException(status_code=503, detail="photo search is not configured")
        try:
            hits = search_photos(session, deps.claude, body.intention, body.n)
        except SearchError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        session.add(AuditEntry(actor=user.role, action="search_photos", target="media", detail_json={"n": body.n}))
        session.commit()
        return [{"id": h.media_id, "notes": h.notes, "reason": h.reason} for h in hits]


    @app.get("/api/posts/{post_id}/image")
    def post_preview(post_id: int, user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        """The post as it will be published: the rendered image, for the review screens."""
        from .post_image import render_post_image

        post = session.get(Post, post_id)
        if post is None or not post.media_ids:
            raise HTTPException(status_code=404, detail="post not found")
        if not deps.font_path or deps.drive is None:
            raise HTTPException(status_code=503, detail="post images are not configured")
        media = session.get(Media, post.media_ids[0])
        if media is None:
            raise HTTPException(status_code=404, detail="photo not found")
        key = (post.id, media.id, post.caption, deps.font_path)
        jpeg = _post_images.get(key)
        if jpeg is None:
            from .drive import DriveError

            try:
                data = deps.drive.download(media.drive_file_id)
            except DriveError as exc:
                raise HTTPException(status_code=503, detail="the photo could not be fetched from Drive; try again") from exc
            jpeg = render_post_image(data, post.caption, deps.font_path)
            _post_images.put(key, jpeg)
        return Response(content=jpeg, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})

    @app.post("/api/media/upload")
    async def upload_media(file: UploadFile = File(...), user: auth.User = Depends(get_user),
                           session: Session = Depends(session_scope)):
        """A photo or video from the studio. Photos are scored like Drive photos; videos are used as they are."""
        from .media_store import MAX_UPLOAD_BYTES, UploadError, save_upload

        if not deps.upload_dir:
            raise HTTPException(status_code=503, detail="uploads are not configured")
        data = await file.read(MAX_UPLOAD_BYTES + 1)
        try:
            media = save_upload(session, deps.upload_dir, file.filename or "", data, deps.clock())
        except UploadError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if media.kind == "photo" and media.score is None and deps.claude is not None and deps.drive is not None:
            # Review the photo at once, so it can be used without waiting for the background review.
            from .photos import score_photo

            try:
                score_photo(session, deps.claude, media, deps.drive.download(media.drive_file_id))
            except Exception as exc:  # the photo stays in the library, marked as not yet reviewed
                log.warning("photo %s could not be reviewed on upload: %s", media.id, exc)
        return {"id": media.id, "kind": media.kind, "width": media.width, "height": media.height,
                "reviewed": media.score is not None}

    @app.get("/api/posts/{post_id}/video")
    def post_video(post_id: int, user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        """The video as this post will publish it, with its headline, for the review screens."""
        from .media_store import post_video_bytes

        post = session.get(Post, post_id)
        media = session.get(Media, post.media_ids[0]) if post and post.media_ids else None
        if media is None or media.kind != "video" or not deps.font_path or not deps.upload_dir:
            raise HTTPException(status_code=404, detail="video not found")
        data = post_video_bytes(media, post.caption, deps.upload_dir, deps.font_path,
                                prerendered=bool((post.source_refs or {}).get("reel_from_photo")))
        voiceover = (post.source_refs or {}).get("voiceover")
        track_url = (post.source_refs or {}).get("audio_preview_url")
        if track_url:
            # Review only: the track is mixed into the picture so they play together. Publishing uses Instagram's copy.
            from .media_store import UploadError, fetch_track, mix_track

            try:
                data = mix_track(data, fetch_track(track_url))
            except UploadError as exc:
                raise HTTPException(status_code=502, detail=str(exc))
        if voiceover:
            # Added after the music, so the track plays quietly under the voice.
            from .media_store import add_voiceover, voiceover_path

            data = add_voiceover(data, voiceover_path(deps.upload_dir, voiceover),
                                 loop_video=bool(post.source_refs.get("reel_from_photo")))
        return Response(content=data, media_type="video/mp4", headers={"Cache-Control": "private, max-age=300"})

    @app.get("/api/media/{media_id}/file")
    def media_file(media_id: int, user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        """The original file, for the review screens: a photo or a video."""
        media = session.get(Media, media_id)
        if media is None or deps.drive is None:
            raise HTTPException(status_code=404, detail="file not found")
        data = deps.drive.download(media.drive_file_id)
        kind = "video/quicktime" if media.drive_file_id.lower().endswith(".mov") else "video/mp4"
        content_type = kind if media.kind == "video" else "image/jpeg"
        return Response(content=data, media_type=content_type, headers={"Cache-Control": "private, max-age=300"})

    @app.get("/api/media/{media_id}/thumbnail")
    def media_thumbnail(media_id: int, user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        from .photos import thumbnail_jpeg

        media = session.get(Media, media_id)
        if media is None:
            raise HTTPException(status_code=404, detail="photo not found")
        if media.thumbnail is None:
            if deps.drive is None:
                raise HTTPException(status_code=503, detail="Drive is not configured")
            from .drive import DriveError
            from .media_store import thumbnail_source

            try:
                media.thumbnail = thumbnail_jpeg(thumbnail_source(media, deps.drive.download(media.drive_file_id)))
            except DriveError as exc:
                raise HTTPException(status_code=503, detail="the photo could not be fetched from Drive; try again") from exc
            session.commit()
        thumb = media.thumbnail
        return Response(content=thumb, media_type="image/jpeg",
                        headers={"Cache-Control": "private, max-age=3600"})

    @app.get("/api/class-sets")
    def list_class_sets(user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        rows = session.scalars(select(ClassSet).order_by(ClassSet.title)).all()
        return [{"id": r.id, "title": r.title, "summary": r.summary} for r in rows]

    @app.get("/api/class-posts/suggested-dates")
    def suggested(user: auth.User = Depends(get_user)):
        from .class_posts import suggested_dates

        return [d.isoformat() for d in suggested_dates(deps.clock().date())]

    @app.get("/api/audio/search")
    def search_audio(q: str = "", user: auth.User = Depends(get_user)):
        """Music from Instagram's library that can be attached to a video post."""
        if deps.audio_search is None:
            raise HTTPException(status_code=503, detail="music search is not available: Instagram is not connected")
        try:
            return deps.audio_search(q[:100])
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"the music library could not be searched: {exc}")

    class ReelBody(BaseModel):
        seconds: int = Field(default=10, ge=3, le=60)

    @app.post("/api/posts/{post_id}/make-reel")
    def make_reel(post_id: int, body: ReelBody, user: auth.User = Depends(get_user),
                  session: Session = Depends(session_scope)):
        """Turn this post's photo into a short video with its headline. The result is a video post."""
        post = post_or_404(session, post_id)
        _make_reel(session, post, body.seconds, user.role)
        return _post_view(post)

    def _make_reel(session: Session, post: Post, seconds: int, actor: str) -> None:
        import tempfile
        from pathlib import Path

        from .media_store import UploadError, render_still_reel, save_upload

        media = session.get(Media, post.media_ids[0]) if post.media_ids else None
        if media is None or media.kind != "photo":
            raise HTTPException(status_code=409, detail="only a photo post can be made into a reel")
        if post.status not in ("draft", "approved", "needs_human"):
            raise HTTPException(status_code=409, detail=f"a {post.status} post cannot be changed")
        if deps.drive is None or not deps.font_path or not deps.upload_dir:
            raise HTTPException(status_code=503, detail="reels are not configured")
        photo = deps.drive.download(media.drive_file_id)
        with tempfile.TemporaryDirectory(dir=deps.upload_dir) as folder:
            out = Path(folder) / "reel.mp4"
            try:
                started = time.monotonic()
                render_still_reel(photo, post.caption, deps.font_path, float(seconds), out)
                rendered = time.monotonic()
                reel = save_upload(session, deps.upload_dir, "reel.mp4", out.read_bytes(), deps.clock())
                log.info("make_reel post=%s seconds=%s render=%.1fs save=%.1fs", post.id, seconds,
                         rendered - started, time.monotonic() - rendered)
            except UploadError as exc:
                raise HTTPException(status_code=409, detail=str(exc))
        # A reel belongs to its post: it is kept out of the photo library.
        reel.hidden = True
        reel.notes = "Reel from photo"
        session.commit()
        post.media_ids = [reel.id]
        post.source_refs = {**(post.source_refs or {}), "reel_from_photo": True}
        session.add(AuditEntry(actor=actor, action="make_reel", target=f"post:{post.id}"))
        session.commit()

    def _editable_post(session: Session, post_id: int) -> Post:
        post = post_or_404(session, post_id)
        if post.status not in ("draft", "approved", "needs_human"):
            raise HTTPException(status_code=409, detail=f"a {post.status} post's voice-over cannot be changed")
        return post

    def _set_voiceover(session: Session, post: Post, name: str | None, actor: str) -> None:
        """Record or clear the post's voice-over. What will be published changes, so approval is withdrawn."""
        refs = dict(post.source_refs or {})
        old = refs.pop("voiceover", None)
        if name:
            refs["voiceover"] = name
        post.source_refs = refs
        if post.status == "approved":
            post.status = "draft"
        session.add(AuditEntry(actor=actor, action="set_voiceover" if name else "delete_voiceover",
                               target=f"post:{post.id}"))
        session.commit()
        if old and old != name:
            _delete_voiceover_file(old)

    def _delete_voiceover_file(name: str) -> None:
        from .media_store import voiceover_path

        if deps.upload_dir:
            voiceover_path(deps.upload_dir, name).unlink(missing_ok=True)

    @app.put("/api/posts/{post_id}/voiceover")
    def set_voiceover(post_id: int, file: UploadFile = File(...), user: auth.User = Depends(get_user),
                      session: Session = Depends(session_scope)):
        """Save a recording as this post's voice-over, replacing any earlier one. A photo becomes a Reel."""
        from .media_store import (MAX_VIDEO_SECONDS, MAX_VOICEOVER_BYTES, UPLOAD_PREFIX, UploadError,
                                  save_voiceover, video_size)

        post = _editable_post(session, post_id)
        media = session.get(Media, post.media_ids[0]) if post.media_ids else None
        if media is None or media.kind not in ("photo", "video"):
            raise HTTPException(status_code=409, detail="a voice-over needs a photo or video post")
        if not deps.upload_dir:
            raise HTTPException(status_code=503, detail="uploads are not configured")
        data = file.file.read(MAX_VOICEOVER_BYTES + 1)
        try:
            limit = MAX_VIDEO_SECONDS
            if media.kind == "video" and not (post.source_refs or {}).get("reel_from_photo"):
                duration, _, _ = video_size(Path(deps.upload_dir) / media.drive_file_id[len(UPLOAD_PREFIX):])
                limit = min(limit, duration)
            name, seconds = save_voiceover(deps.upload_dir, post.id, data, limit)
        except UploadError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if media.kind == "photo":
            try:
                _make_reel(session, post, reel_seconds(math.ceil(seconds)), user.role)
            except Exception:
                _delete_voiceover_file(name)
                raise
        _set_voiceover(session, post, name, user.role)
        return _post_view(post)

    @app.delete("/api/posts/{post_id}/voiceover")
    def delete_voiceover(post_id: int, user: auth.User = Depends(get_user),
                         session: Session = Depends(session_scope)):
        post = _editable_post(session, post_id)
        if not (post.source_refs or {}).get("voiceover"):
            raise HTTPException(status_code=404, detail="this post has no voice-over")
        _set_voiceover(session, post, None, user.role)
        return _post_view(post)

    class AudioBody(BaseModel):
        audio_id: str | None = Field(default=None, max_length=64)
        title: str | None = Field(default=None, max_length=200)
        preview_url: str | None = Field(default=None, max_length=2000)
        duration_seconds: int | None = Field(default=None, ge=0, le=36000)

    @app.put("/api/posts/{post_id}/audio")
    def set_audio(post_id: int, body: AudioBody, user: auth.User = Depends(get_user),
                  session: Session = Depends(session_scope)):
        """Choose the music for a video post, or clear it. Only video posts take music."""
        started = time.monotonic()
        post = post_or_404(session, post_id)
        media = session.get(Media, post.media_ids[0]) if post.media_ids else None
        if media is None or media.kind not in ("photo", "video"):
            raise HTTPException(status_code=409, detail="music can only be added to a photo or video post")
        if post.status not in ("draft", "approved", "needs_human"):
            raise HTTPException(status_code=409, detail=f"a {post.status} post's music cannot be changed")
        if body.audio_id and media.kind == "photo":
            # A still picture with music is a Reel, as long as the music: at most 60 seconds, at least 3.
            _make_reel(session, post, reel_seconds(body.duration_seconds), user.role)
        refs = dict(post.source_refs or {})
        if body.audio_id:
            refs["audio_id"], refs["audio_title"] = body.audio_id, body.title or "Music"
            if body.preview_url and body.preview_url.startswith("https://"):
                refs["audio_preview_url"] = body.preview_url
        else:
            for key in ("audio_id", "audio_title", "audio_preview_url"):
                refs.pop(key, None)
        post.source_refs = refs
        session.add(AuditEntry(actor=user.role, action="set_audio", target=f"post:{post.id}"))
        session.commit()
        log.info("set_audio post=%s audio=%s total=%.1fs", post.id, bool(body.audio_id),
                 time.monotonic() - started)
        return _post_view(post)

    @app.post("/api/posts/from-text")
    def create_text_post(body: TextPostBody, user: auth.User = Depends(get_user),
                         session: Session = Depends(session_scope)):
        """A draft written from the studio's own words, with no class set."""
        from datetime import datetime as _datetime

        from .class_posts import ClassPostError, compose_from_text

        if deps.claude is None:
            raise HTTPException(status_code=503, detail="drafting is not configured")
        when = _event_time(body.date, body.time)
        try:
            post = compose_from_text(session, deps.claude, body.text, body.media_id, when, deps.clock())
        except ClassPostError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        session.add(AuditEntry(actor=user.role, action="compose_text_post", target=f"post:{post.id}"))
        session.commit()
        return _post_view(post)

    @app.post("/api/class-posts")
    def create_class_post(body: ClassPostBody, user: auth.User = Depends(get_user),
                          session: Session = Depends(session_scope)):
        from datetime import datetime as _datetime

        from .class_posts import ClassPostError, compose

        if deps.claude is None:
            raise HTTPException(status_code=503, detail="drafting is not configured")
        when = _event_time(body.date, body.time)
        try:
            post = compose(session, deps.claude, body.class_set_ids, body.media_id, when, deps.clock())
        except ClassPostError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        session.add(AuditEntry(actor=user.role, action="compose_class_post", target=f"post:{post.id}"))
        session.commit()
        return _post_view(post)

    @app.delete("/api/media/{media_id}")
    def remove_media(media_id: int, user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        """Take a photo or video out of the library. Posts already made with it keep their picture; uploaded files are
        deleted from the server. Drive files are not touched: the photo simply stops being offered."""
        media = session.get(Media, media_id)
        if media is None:
            raise HTTPException(status_code=404, detail="photo not found")
        media.hidden = True
        if media.drive_file_id.startswith("upload:") and deps.upload_dir:
            from pathlib import Path

            path = Path(deps.upload_dir) / media.drive_file_id[len("upload:"):]
            path.unlink(missing_ok=True)
        session.add(AuditEntry(actor=user.role, action="remove_media", target=f"media:{media_id}"))
        session.commit()
        return {"id": media.id, "removed": True}

    @app.post("/api/posts/{post_id}/post-it")
    def post_it(post_id: int, user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        """Approve a draft and set it to go out at the next publishing run."""
        from .review import ReviewError, approve

        post = post_or_404(session, post_id)
        try:
            if post.status == "draft":
                approve(session, post, user.role)
            if post.status != "approved":
                raise ReviewError(f"a {post.status} post cannot be posted now")
        except (ReviewError, IllegalTransition) as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        post.scheduled_at = deps.clock().replace(tzinfo=None)
        session.add(AuditEntry(actor=user.role, action="post_it", target=f"post:{post.id}"))
        session.commit()
        return _post_view(post)

    @app.post("/api/posts/single")
    def create_single_post(body: SinglePostBody, user: auth.User = Depends(get_user),
                           session: Session = Depends(session_scope)):
        """A post with its own photo or video and caption, not tied to a class."""
        from datetime import datetime as _datetime

        from .class_posts import ClassPostError, compose_single

        try:
            when = _datetime.fromisoformat(f"{body.date}T{body.time}")
        except ValueError:
            raise HTTPException(status_code=400, detail="date or time is not valid")
        try:
            post = compose_single(session, body.media_id, body.caption, body.hashtags, when, deps.clock())
        except ClassPostError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        session.add(AuditEntry(actor=user.role, action="create_single_post", target=f"post:{post.id}"))
        session.commit()
        return _post_view(post)

    @app.get("/api/instagram/status")
    def instagram_status(user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        connected = session.get(Setting, "ig_user_id")
        expires = session.get(Setting, "ig_token_expires_at")
        username = session.get(Setting, "ig_username")
        return {"connected": connected is not None,
                "username": username.value_json if username is not None else None,
                "token_expires_at": expires.value_json if expires is not None else None,
                "configured": deps.instagram is not None}

    @app.get("/api/instagram/connect")
    def instagram_connect(user: auth.User = Depends(get_user), session: Session = Depends(session_scope)):
        if deps.instagram is None:
            raise HTTPException(status_code=503, detail="Instagram is not configured")
        return RedirectResponse(deps.instagram.start(session), status_code=302)

    @app.get("/api/instagram/callback")
    def instagram_callback(code: str, state: str, session: Session = Depends(session_scope)):
        # Facebook redirects the browser here from another site, so the session cookie (SameSite=strict) is not sent.
        # The one-time state value, created when the connection was started, is what proves this response is ours.
        from .token_check import TokenError

        if deps.instagram is None:
            raise HTTPException(status_code=503, detail="Instagram is not configured")
        try:
            deps.instagram.finish(session, code.split("#")[0], state, deps.clock())
        except TokenError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        session.add(AuditEntry(actor="system", action="instagram_connected", target="instagram"))
        session.commit()
        return RedirectResponse("/", status_code=302)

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
        connected = session.get(Setting, "ig_user_id")
        expires = session.get(Setting, "ig_token_expires_at")
        return {
            "posting_paused": _paused(session),
            "instagram_connected": connected is not None,
            "instagram_token_expires_at": expires.value_json if expires is not None else None,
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

    @app.post("/api/jobs/sync")
    def run_sync(user: auth.User = Depends(owner)):
        if deps.jobs.sync is None:
            raise HTTPException(status_code=503, detail="Drive sync is not configured")
        return deps.jobs.sync()

    @app.post("/api/jobs/learn-style")
    def run_learn(user: auth.User = Depends(get_user)):
        if deps.jobs.learn is None:
            raise HTTPException(status_code=503, detail="learning from posts is not configured")
        return deps.jobs.learn()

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

        frontend_root = deps.frontend_dir.resolve()

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith(("api/", "media/")):
                raise HTTPException(status_code=404)
            # The install files and icons live at the site root, so serve them directly.
            # Only the named files and the icons folder are allowed; everything else is the app shell.
            if path in PWA_ROOT_FILES or path.startswith("icons/"):
                candidate = (frontend_root / path).resolve()
                if candidate.is_file() and candidate.is_relative_to(frontend_root):
                    if path == "manifest.webmanifest":
                        return FileResponse(candidate, media_type="application/manifest+json",
                                            headers={"Cache-Control": "no-cache"})
                    if path == "sw.js":
                        # Must revalidate, so a deployed service worker update is picked up.
                        return FileResponse(candidate, media_type="text/javascript",
                                            headers={"Cache-Control": "no-cache"})
                    return FileResponse(candidate)
            return FileResponse(deps.frontend_dir / "index.html", headers={"Cache-Control": "no-store"})

    return app


def _set(session: Session, key: str, value: Any) -> None:
    row = session.get(Setting, key)
    if row is None:
        session.add(Setting(key=key, value_json=value))
    else:
        row.value_json = value


