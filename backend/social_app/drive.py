import hashlib
import io
from dataclasses import dataclass
from typing import Protocol

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Media

READONLY_SCOPE = "https://www.googleapis.com/auth/drive.readonly"
IMAGE_MIME_PREFIX = "image/"


@dataclass(frozen=True)
class DriveFile:
    file_id: str
    name: str
    mime_type: str


class DriveError(Exception):
    pass


class DriveClient(Protocol):
    def list_files(self, folder_id: str) -> list[DriveFile]: ...

    def download(self, file_id: str) -> bytes: ...

    def export_text(self, file_id: str) -> bytes: ...

    def export_pdf(self, file_id: str) -> bytes: ...

    def describe(self, file_id: str) -> dict: ...


GOOGLE_DOC_MIME = "application/vnd.google-apps.document"


class GoogleDriveClient:
    """Read-only Drive access. With a key file, it uses that service account; without one, it uses the identity the
    VM runs as. Either way the identity needs access only to the folders shared with it, and this client requests
    the drive.readonly scope and nothing broader."""

    def __init__(self, service_account_file: str | None):
        from googleapiclient.discovery import build

        if service_account_file:
            from google.oauth2 import service_account

            credentials = service_account.Credentials.from_service_account_file(
                service_account_file, scopes=[READONLY_SCOPE])
        else:
            import google.auth

            credentials, _ = google.auth.default(scopes=[READONLY_SCOPE])
        self._service = build("drive", "v3", credentials=credentials, cache_discovery=False)

    def list_files(self, folder_id: str) -> list[DriveFile]:
        files: list[DriveFile] = []
        page_token = None
        while True:
            response = self._service.files().list(
                q=f"'{folder_id}' in parents and trashed = false",
                fields="nextPageToken, files(id, name, mimeType)",
                pageSize=200,
                pageToken=page_token,
            ).execute()
            files += [DriveFile(f["id"], f["name"], f["mimeType"]) for f in response.get("files", [])]
            page_token = response.get("nextPageToken")
            if not page_token:
                return files

    def download(self, file_id: str) -> bytes:
        return self._fetch(lambda: self._service.files().get_media(fileId=file_id))

    def export_text(self, file_id: str) -> bytes:
        return self._fetch(lambda: self._service.files().export_media(fileId=file_id, mimeType="text/plain"))

    def export_pdf(self, file_id: str) -> bytes:
        return self._fetch(lambda: self._service.files().export_media(fileId=file_id, mimeType="application/pdf"))

    def describe(self, file_id: str) -> dict:
        return self._service.files().get(fileId=file_id, fields="name,mimeType").execute()

    @staticmethod
    def _fetch(make_request) -> bytes:
        """Download with a fresh request each attempt, so a failed token refresh is not retried with the same state."""
        import time

        from googleapiclient.http import MediaIoBaseDownload

        last: Exception | None = None
        for attempt in range(3):
            buffer = io.BytesIO()
            try:
                downloader = MediaIoBaseDownload(buffer, make_request())
                done = False
                while not done:
                    _, done = downloader.next_chunk()
                return buffer.getvalue()
            except Exception as exc:
                last = exc
                time.sleep(0.5 * (attempt + 1))
        raise DriveError(f"the file could not be downloaded from Drive: {last}") from last


@dataclass(frozen=True)
class DiscoveryResult:
    added: int
    duplicates: int
    skipped_non_images: int


def discover_photos(session: Session, client: DriveClient, folder_id: str) -> DiscoveryResult:
    """Create a media record for each new image in the folder. An image whose bytes match an existing
    record is not recorded twice, and files already known by Drive id are not downloaded again."""
    known_ids = set(session.scalars(select(Media.drive_file_id)))
    added = duplicates = skipped = 0
    for drive_file in client.list_files(folder_id):
        if not drive_file.mime_type.startswith(IMAGE_MIME_PREFIX):
            skipped += 1
            continue
        if drive_file.file_id in known_ids:
            continue
        data = client.download(drive_file.file_id)
        digest = hashlib.sha256(data).hexdigest()
        if session.scalar(select(Media.id).where(Media.sha256 == digest)) is not None:
            duplicates += 1
            continue
        with Image.open(io.BytesIO(data)) as image:
            width, height = image.size
        session.add(Media(drive_file_id=drive_file.file_id, sha256=digest, width=width, height=height))
        session.flush()
        known_ids.add(drive_file.file_id)
        added += 1
    session.commit()
    return DiscoveryResult(added=added, duplicates=duplicates, skipped_non_images=skipped)
