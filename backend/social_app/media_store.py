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
MAX_VIDEO_SECONDS = 60.0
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
    stored_name = f"{digest}{suffix}"
    existing = session.scalar(select(Media).where(
        (Media.sha256 == digest) | (Media.drive_file_id == f"{UPLOAD_PREFIX}{stored_name}")))
    if existing is not None:
        # The same file uploaded again brings it back into the library if it was removed earlier.
        if existing.hidden:
            existing.hidden = False
            session.commit()
        return existing

    folder = Path(upload_dir)
    folder.mkdir(parents=True, exist_ok=True)
    stored = f"{digest}{suffix}"
    path = folder / stored
    if suffix in VIDEO_EXTENSIONS:
        path.write_bytes(data)
        try:
            duration, _, _ = video_size(path)
            if duration <= 0:
                raise UploadError("the video has no length; try exporting it again")
            trim_to_limit(path)
            _, width, height = video_size(path)
        except UploadError:
            path.unlink(missing_ok=True)
            raise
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


def _run_ffmpeg(args: list[str]) -> None:
    # Renders run at the lowest CPU priority and on one thread, so the web app stays responsive on the
    # 2-vCPU VM while a long photo Reel (up to 60 s) is encoded.
    result = subprocess.run(["nice", "-n", "19", "ffmpeg", "-v", "error", "-y", "-threads", "1", *args],
                            capture_output=True, text=True, timeout=600)
    if result.returncode != 0:
        raise UploadError(f"the video could not be processed: {result.stderr.strip()[-200:]}")


def trim_to_limit(path: Path) -> None:
    """Cut the video to MAX_VIDEO_SECONDS, re-encoding so the cut is exact. Shorter videos are left alone."""
    duration, _, _ = video_size(path)
    if duration <= MAX_VIDEO_SECONDS:
        return
    trimmed = path.with_name(path.stem + ".trim" + path.suffix)
    _run_ffmpeg(["-i", str(path), "-t", str(int(MAX_VIDEO_SECONDS)), "-c:v", "libx264", "-preset", "veryfast",
                 "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", str(trimmed)])
    trimmed.replace(path)


def render_post_video(source: Path, caption: str, font_path: str, out: Path) -> None:
    """The clip as it will be published: cropped to 4:5, cut to the limit, with the headline panel over the whole of it."""
    from PIL import Image

    from .post_image import headline_panel

    with tempfile.TemporaryDirectory() as folder:
        frame_path = Path(folder) / "frame.jpg"
        _run_ffmpeg(["-ss", "0.5", "-i", str(source), "-frames:v", "1", str(frame_path)])
        frame = Image.open(frame_path).convert("RGB")
        panel = headline_panel(caption, font_path, frame)
        args = ["-i", str(source)]
        if panel is None:
            filters = "[0:v]scale=1080:1350:force_original_aspect_ratio=increase,crop=1080:1350[out]"
        else:
            panel_path = Path(folder) / "panel.png"
            panel_path.write_bytes(panel)
            args += ["-i", str(panel_path)]
            filters = ("[0:v]scale=1080:1350:force_original_aspect_ratio=increase,crop=1080:1350[base];"
                       "[base][1:v]overlay=0:0[out]")
        _run_ffmpeg([*args, "-filter_complex", filters, "-map", "[out]", "-map", "0:a?",
                     "-t", str(int(MAX_VIDEO_SECONDS)), "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                     "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", str(out)])


VOICEOVER_FOLDER = "voiceovers"
MAX_VOICEOVER_BYTES = 10 * 1024 * 1024
# How loud the video's own sound (or the music) stays under the voice.
BACKGROUND_VOLUME = 0.2


def voiceover_path(upload_dir: str, name: str) -> Path:
    return Path(upload_dir) / VOICEOVER_FOLDER / name


def save_voiceover(upload_dir: str, post_id: int, data: bytes, max_seconds: float) -> tuple[str, float]:
    """Store a browser recording (WebM or MP4) as AAC, cut to max_seconds. Returns the file name and length."""
    if not data:
        raise UploadError("the recording is empty")
    if len(data) > MAX_VOICEOVER_BYTES:
        raise UploadError("the recording is larger than 10 MB")
    folder = Path(upload_dir) / VOICEOVER_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    name = f"post-{post_id}-{hashlib.sha256(data).hexdigest()[:16]}.m4a"
    out = folder / name
    with tempfile.TemporaryDirectory(dir=folder) as work:
        source, converted = Path(work) / "recording", Path(work) / "voice.m4a"
        source.write_bytes(data)
        _run_ffmpeg(["-i", str(source), "-vn", "-t", f"{max_seconds:.3f}", "-c:a", "aac", "-b:a", "128k",
                     str(converted)])
        seconds = float((_probe(converted).get("format") or {}).get("duration") or 0)
        if seconds <= 0:
            raise UploadError("the recording has no sound in it; try recording again")
        converted.replace(out)
    return name, seconds


def add_voiceover(video: bytes, voice: Path, loop_video: bool = False) -> bytes:
    """The video with the voice over its own sound, which is turned down. The picture is not re-encoded.
    loop_video repeats a still-photo reel that is shorter than the voice; other videos keep their length."""
    with tempfile.TemporaryDirectory() as folder:
        source, out = Path(folder) / "video.mp4", Path(folder) / "voiced.mp4"
        source.write_bytes(video)
        data = _probe(source)
        seconds = float((data.get("format") or {}).get("duration") or 0)
        loop: list[str] = []
        if loop_video:
            voice_seconds = float((_probe(voice).get("format") or {}).get("duration") or 0)
            seconds = min(MAX_VIDEO_SECONDS, max(seconds, voice_seconds))
            loop = ["-stream_loop", "-1"]
        if any(s.get("codec_type") == "audio" for s in data.get("streams", [])):
            filters = (f"[0:a]volume={BACKGROUND_VOLUME},apad[bg];[1:a]apad[vo];"
                       "[bg][vo]amix=inputs=2:normalize=0[a]")
        else:
            filters = "[1:a]apad[a]"
        _run_ffmpeg([*loop, "-i", str(source), "-i", str(voice), "-filter_complex", filters, "-map", "0:v",
                     "-map", "[a]", "-t", f"{seconds:.3f}", "-c:v", "copy", "-c:a", "aac",
                     "-movflags", "+faststart", str(out)])
        return out.read_bytes()


def post_video_bytes(media: Media, caption: str, upload_dir: str, font_path: str, prerendered: bool = False,
                     voiceover: str | None = None) -> bytes:
    """The video as this post will publish it. Rendered once per caption and cached on the server. A reel made from a
    photo already has its headline and length, so it is served as it is."""
    if prerendered:
        data = (Path(upload_dir) / media.drive_file_id[len(UPLOAD_PREFIX):]).read_bytes()
    else:
        data = _captioned_video(media, caption, upload_dir, font_path)
    if voiceover:
        data = add_voiceover(data, voiceover_path(upload_dir, voiceover), loop_video=prerendered)
    return data


def _captioned_video(media: Media, caption: str, upload_dir: str, font_path: str) -> bytes:
    import hashlib as _hashlib

    source = Path(upload_dir) / media.drive_file_id[len(UPLOAD_PREFIX):]
    key = _hashlib.sha256(f"{media.sha256}|{caption}|{font_path}|panel-60-transparent".encode("utf-8")).hexdigest()
    cache = Path(upload_dir) / "rendered"
    cache.mkdir(parents=True, exist_ok=True)
    out = cache / f"{key}.mp4"
    if not out.exists():
        partial = cache / f"{key}.partial.mp4"
        render_post_video(source, caption, font_path, partial)
        partial.replace(out)
    return out.read_bytes()


STILL_CLIP_SECONDS = 2


def render_still_reel(photo: bytes, caption: str, font_path: str, seconds: float, out: Path) -> None:
    """A still photo as a short video: the 4:5 crop held for `seconds`, with the headline panel over it and no sound.
    Music is added when the Reel is published."""
    from PIL import Image

    from .photos import render_formats
    from .post_image import headline_panel

    with tempfile.TemporaryDirectory() as folder:
        still = Path(folder) / "still.jpg"
        still.write_bytes(render_formats(photo)["4:5"])
        frame = Image.open(still).convert("RGB")
        panel = headline_panel(caption, font_path, frame)
        # The picture never changes, so encode one short clip and repeat it with stream copy. Encoding
        # every frame of a 60-second Reel took minutes on the 2-vCPU VM.
        clip = Path(folder) / "clip.mp4"
        args = ["-loop", "1", "-t", str(STILL_CLIP_SECONDS), "-i", str(still)]
        if panel is None:
            filters = "[0:v]scale=1080:1350,setsar=1[out]"
        else:
            panel_path = Path(folder) / "panel.png"
            panel_path.write_bytes(panel)
            args += ["-i", str(panel_path)]
            filters = "[0:v]scale=1080:1350,setsar=1[base];[base][1:v]overlay=0:0[out]"
        _run_ffmpeg([*args, "-filter_complex", filters, "-map", "[out]", "-r", "30", "-c:v", "libx264",
                     "-preset", "veryfast", "-tune", "stillimage", "-crf", "23", "-pix_fmt", "yuv420p", str(clip)])
        _run_ffmpeg(["-stream_loop", "-1", "-i", str(clip), "-t", str(seconds), "-c", "copy",
                     "-movflags", "+faststart", str(out)])


def mix_track(video: bytes, track: bytes) -> bytes:
    """The video with the music track as its sound, for review only. The track is cut to the video's length."""
    with tempfile.TemporaryDirectory() as folder:
        video_path, track_path, out = Path(folder) / "video.mp4", Path(folder) / "track.mp4", Path(folder) / "mixed.mp4"
        video_path.write_bytes(video)
        track_path.write_bytes(track)
        _run_ffmpeg(["-i", str(video_path), "-i", str(track_path), "-map", "0:v", "-map", "1:a",
                     "-c:v", "copy", "-c:a", "aac", "-shortest", "-movflags", "+faststart", str(out)])
        return out.read_bytes()


TRACK_HOST_SUFFIX = ".fbcdn.net"


def fetch_track(url: str) -> bytes:
    """The music preview from Meta's audio library. Only Meta's own media hosts are fetched."""
    import httpx
    from urllib.parse import urlsplit

    host = urlsplit(url).hostname or ""
    if urlsplit(url).scheme != "https" or not host.endswith(TRACK_HOST_SUFFIX):
        raise UploadError("the track's preview is not from Meta's music library")
    response = httpx.get(url, timeout=60, follow_redirects=False)
    if response.status_code != 200 or not response.content:
        raise UploadError("the track's preview could not be downloaded")
    return response.content
