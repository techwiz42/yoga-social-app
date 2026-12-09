from collections.abc import Callable
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import sessionmaker

from .content_safety import release_problem
from .drive import DriveClient
from .models import Media
from .photos import render_formats
from .signed_urls import FEED_FORMATS, verify


def build_router(
    session_factory: sessionmaker,
    drive: DriveClient,
    secret: bytes,
    clock: Callable[[], datetime],
    font_path: str = "",
    upload_dir: str = "",
) -> APIRouter:
    """Serves crops of released or people-free photos to Meta. A request must carry a signature issued for a
    specific photo and format, and the signature expires. The release rule is checked again at request time,
    so a photo that loses its release stops being served even while a link is still valid."""
    router = APIRouter()

    @router.get("/videos/{post_id}")
    def serve_video(post_id: int, exp: int = Query(...), sig: str = Query(...)) -> Response:
        from .media_store import post_video_bytes
        from .models import Post
        from .signed_urls import verify_video

        if not upload_dir or not verify_video(secret, post_id, exp, sig, clock()):
            raise HTTPException(status_code=403)
        with session_factory() as session:
            post = session.get(Post, post_id)
            media = session.get(Media, post.media_ids[0]) if post and post.media_ids else None
            if media is None or media.kind != "video":
                raise HTTPException(status_code=404)
            if release_problem(media.people_present, media.has_release) is not None:
                raise HTTPException(status_code=403)
            caption = post.caption
            prerendered = bool((post.source_refs or {}).get("reel_from_photo"))
            voiceover = (post.source_refs or {}).get("voiceover")
        data = post_video_bytes(media, caption, upload_dir, font_path, prerendered=prerendered, voiceover=voiceover)
        return Response(content=data, media_type="video/mp4", headers={"Cache-Control": "no-store"})

    @router.get("/media/{media_id}/{fmt}")
    def serve(media_id: int, fmt: str, exp: int = Query(...), sig: str = Query(...)) -> Response:
        now = clock()
        if fmt not in FEED_FORMATS or not verify(secret, media_id, fmt, exp, sig, now):
            raise HTTPException(status_code=403)
        with session_factory() as session:
            media = session.get(Media, media_id)
            if media is None:
                raise HTTPException(status_code=404)
            if release_problem(media.people_present, media.has_release) is not None:
                raise HTTPException(status_code=403)
            data = drive.download(media.drive_file_id)
        jpeg = render_formats(data)[fmt.replace("x", ":")]
        return Response(content=jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @router.get("/posts/{post_id}/image")
    def serve_post(post_id: int, exp: int = Query(...), sig: str = Query(...)) -> Response:
        from .models import Post
        from .post_image import render_post_image
        from .signed_urls import verify_post

        if not font_path:
            raise HTTPException(status_code=503, detail="the post font is not configured")
        if not verify_post(secret, post_id, exp, sig, clock()):
            raise HTTPException(status_code=403)
        with session_factory() as session:
            post = session.get(Post, post_id)
            if post is None or not post.media_ids:
                raise HTTPException(status_code=404)
            media = session.get(Media, post.media_ids[0])
            if media is None or release_problem(media.people_present, media.has_release) is not None:
                raise HTTPException(status_code=403)
            caption = post.caption
            data = drive.download(media.drive_file_id)
        jpeg = render_post_image(data, caption, font_path)
        return Response(content=jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    return router

