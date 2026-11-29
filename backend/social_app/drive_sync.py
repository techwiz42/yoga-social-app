import hashlib
from dataclasses import dataclass

from sqlalchemy.orm import Session

from .claude import Claude
from .documents import SUPPORTED_KINDS
from .drive import GOOGLE_DOC_MIME, DriveClient, discover_photos
from .ingest import ingest_schedule
from .models import Setting
from .photos import score_unscored

SEEN_SETTING = "class_set_hashes"


@dataclass(frozen=True)
class SyncReport:
    photos_added: int
    photos_scored: int
    class_sets_ingested: int
    class_sets_unchanged: int


def _class_set_name(name: str, mime: str) -> str | None:
    if mime == GOOGLE_DOC_MIME:
        return f"{name}.txt"
    if any(name.lower().endswith(f".{kind}") for kind in SUPPORTED_KINDS):
        return name
    return None


def sync(session: Session, drive: DriveClient, claude: Claude, photo_folder: str, class_sets_folder: str) -> SyncReport:
    """One pass over both Drive folders. Photos are discovered and scored. Class sets are ingested when their content
    has changed since the last pass, so an owner's resolved inbox items do not reappear every run."""
    photos = discover_photos(session, drive, photo_folder)
    scored = score_unscored(session, claude, drive)

    seen_row = session.get(Setting, SEEN_SETTING)
    seen: dict[str, str] = dict(seen_row.value_json) if seen_row is not None else {}
    ingested = unchanged = 0
    for item in drive.list_files(class_sets_folder):
        name = _class_set_name(item.name, item.mime_type)
        if name is None:
            continue
        data = drive.export_text(item.file_id) if item.mime_type == GOOGLE_DOC_MIME else drive.download(item.file_id)
        digest = hashlib.sha256(data).hexdigest()
        if seen.get(item.file_id) == digest:
            unchanged += 1
            continue
        ingest_schedule(session, item.file_id, name, data)
        seen[item.file_id] = digest
        ingested += 1

    if seen_row is None:
        session.add(Setting(key=SEEN_SETTING, value_json=seen))
    else:
        seen_row.value_json = seen
    session.commit()
    return SyncReport(photos_added=photos.added, photos_scored=scored.scored, class_sets_ingested=ingested,
                      class_sets_unchanged=unchanged)
