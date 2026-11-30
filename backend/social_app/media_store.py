"""Uploaded photos and videos. Uploads are kept in the upload folder on the server and read the same way as Drive
photos, through MediaFiles, so the rest of the app does not need to know where a file came from."""
import hashlib
import io
import json
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Media

UPLOAD_PREFIX = "upload:"
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
MAX_VIDEO_SECONDS = 20.0
PHOTO_EXTENSIONS = {".jpg", ".jpeg", ".png"}
VIDEO_EXTENSIONS = {".mp4", ".mov"}


class UploadError(ValueError):
    """The file cannot be used; the message says why, in words the studio can act on."""


class MediaFiles:
    """Reads a photo from Drive, or an upload from the upload folder, by its drive_file_id."""

    def __init__(self, drive, upload_dir: str | None):
        self._drive = drive
        self._upload_dir = Path(upload_dir) if upload_dir else None

    def download(self, file_id: str) -> bytes:
        if file_id.startswith(UPLOAD_PREFIX):
            if self._upload_dir is None:
                raise RuntimeError("the upload folder is not configured")
            return (self._upload_dir / file_id[len(UPLOAD_PREFIX):]).read_bytes()
        return self._drive.download(file_id)

    def __getattr__(self, name: str):
        return getattr(self._drive, name)


def _probe(path: Path) -> dict:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise UploadError("the video could not be read; try exporting it again as MP4 or MOV")
    return json.loads(result.stdout or "{}")


def video_size(path: Path) -> tuple[float, int, int]:
    """Duration in seconds, width and height of the first video stream."""
    data = _probe(path)
    duration = float((data.get("format") or {}).get("duration") or 0)
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    if video is None:
        raise UploadError("that file has no video in it")
    return duration, int(video.get("width") or 0), int(video.get("height") or 0)


def video_frame_jpeg(data: bytes) -> bytes:
    """The first moment of a video as a JPEG, for its thumbnail."""
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "clip"
        source.write_bytes(data)
        out = Path(folder) / "frame.jpg"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "0.5", "-i", str(source), "-frames:v", "1", str(out)],
                       check=True, capture_output=True, timeout=120)
        return out.read_bytes()


def thumbnail_source(media: Media, data: bytes) -> bytes:
    """Image bytes to make a thumbnail from: the photo itself, or a frame of a video."""
    return video_frame_jpeg(data) if media.kind == "video" else data


def save_upload(session: Session, upload_dir: str, filename: str, data: bytes, now: datetime) -> Media:
    suffix = Path(filename or "").suffix.lower()
    if suffix not in PHOTO_EXTENSIONS | VIDEO_EXTENSIONS:
        raise UploadError("only JPEG, PNG, MP4 and MOV files can be uploaded")
    if not data:
        raise UploadError("the file is empty")
    if len(data) > MAX_UPLOAD_BYTES:
        raise UploadError("the file is larger than 100 MB")
    digest = hashlib.sha256(data).hexdigest()
    existing = session.scalar(select(Media).where(Media.sha256 == digest, Media.drive_file_id.like(f"{UPLOAD_PREFIX}%")))
    if existing is not None:
        return existing

    folder = Path(upload_dir)
    folder.mkdir(parents=True, exist_ok=True)
    stored = f"{digest}{suffix}"
    path = folder / stored
    if suffix in VIDEO_EXTENSIONS:
        path.write_bytes(data)
        try:
            duration, width, height = video_size(path)
        except UploadError:
            path.unlink(missing_ok=True)
            raise
        if duration <= 0 or duration > MAX_VIDEO_SECONDS:
            path.unlink(missing_ok=True)
            raise UploadError(f"the video must be {int(MAX_VIDEO_SECONDS)} seconds or less")
        kind = "video"
    else:
        try:
            with Image.open(io.BytesIO(data)) as image:
                width, height = image.size
        except Exception as exc:
            raise UploadError("that picture could not be read") from exc
        path.write_bytes(data)
        kind = "photo"

    media = Media(drive_file_id=f"{UPLOAD_PREFIX}{stored}", sha256=digest, width=width, height=height,
                  kind=kind, people_present=kind == "video", has_release=True,
                  notes="Uploaded" + (" video" if kind == "video" else " photo"))
    session.add(media)
    session.commit()
    return media
