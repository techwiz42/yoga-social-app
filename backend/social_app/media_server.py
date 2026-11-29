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
) -> APIRouter:
    """Serves crops of released or people-free photos to Meta. A request must carry a signature issued for a
    specific photo and format, and the signature expires. The release rule is checked again at request time,
    so a photo that loses its release stops being served even while a link is still valid."""
    router = APIRouter()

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

    return router

