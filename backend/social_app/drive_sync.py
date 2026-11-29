import hashlib
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from .claude import BudgetExhausted, Claude
from .class_sets import summarize_class_set, upsert_class_set
from .documents import SUPPORTED_KINDS, extract_text, kind_for
from .drive import GOOGLE_DOC_MIME, DriveClient, discover_photos
from .models import ClassSet
from .photos import score_unscored


@dataclass(frozen=True)
class SyncReport:
    photos_added: int
    photos_scored: int
    class_sets_summarized: int
    class_sets_unchanged: int
    class_sets_pending: int


def _document_name(name: str, mime: str) -> str | None:
    if mime == GOOGLE_DOC_MIME:
        return f"{name}.txt"
    if any(name.lower().endswith(f".{kind}") for kind in SUPPORTED_KINDS):
        return name
    return None


def sync(session: Session, drive: DriveClient, claude: Claude, photo_folder: str, class_sets_folder: str) -> SyncReport:
    """One pass over both Drive folders. Photos are discovered and scored. Each class set is summarized once, and again
    only when its content changes. When the daily model budget runs out, the remaining sets wait for the next pass."""
    photos = discover_photos(session, drive, photo_folder)
    scored = score_unscored(session, claude, drive)

    summarized = unchanged = pending = 0
    budget_spent = False
    for item in drive.list_files(class_sets_folder):
        name = _document_name(item.name, item.mime_type)
        if name is None:
            continue
        data = drive.export_text(item.file_id) if item.mime_type == GOOGLE_DOC_MIME else drive.download(item.file_id)
        digest = hashlib.sha256(data).hexdigest()
        existing = session.scalar(select(ClassSet).where(ClassSet.drive_file_id == item.file_id))
        if existing is not None and existing.content_hash == digest:
            unchanged += 1
            continue
        if budget_spent:
            pending += 1
            continue
        try:
            text = extract_text(kind_for(name), data)
            summary = summarize_class_set(claude, item.file_id, text)
        except BudgetExhausted:
            budget_spent = True
            pending += 1
            continue
        upsert_class_set(session, item.file_id, digest, summary)
        summarized += 1

    session.commit()
    return SyncReport(photos_added=photos.added, photos_scored=scored.scored, class_sets_summarized=summarized,
                      class_sets_unchanged=unchanged, class_sets_pending=pending)
