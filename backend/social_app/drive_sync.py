import hashlib
from dataclasses import dataclass

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from .claude import BudgetExhausted, Claude
from .class_sets import summarize_class_set, summarize_scanned_set, upsert_class_set
from .scan_pages import ScanError, render_pdf_pages

UNREADABLE_SETTING = "unreadable_class_sets"
from .together import TogetherError
from .documents import SUPPORTED_KINDS, extract_text, kind_for
from .drive import GOOGLE_DOC_MIME, DriveClient, DriveError, discover_photos
from .models import ClassSet, InboxItem, Setting
from .photos import score_unscored

MIN_READABLE_CHARS = 20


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


def _unreadable_seen(session: Session) -> dict[str, str]:
    row = session.get(Setting, UNREADABLE_SETTING)
    return dict(row.value_json) if row is not None else {}


def _remember_unreadable(session: Session, drive_file_id: str, digest: str) -> None:
    seen = _unreadable_seen(session)
    seen[drive_file_id] = digest
    row = session.get(Setting, UNREADABLE_SETTING)
    if row is None:
        session.add(Setting(key=UNREADABLE_SETTING, value_json=seen))
    else:
        row.value_json = seen


def _flag_unreadable(session: Session, drive_file_id: str, name: str, reason: str | None = None) -> None:
    source = f"class_set:{drive_file_id}"
    exists = session.scalar(select(InboxItem.id).where(InboxItem.source_ref == source,
                                                       InboxItem.resolved_at.is_(None)))
    if exists is None:
        detail = reason or f"{name} has no readable text and could not be read as a scan."
        session.add(InboxItem(kind="unreadable_class_set", source_ref=source,
                              detail=f"{name}: {detail} It is not searchable until it is replaced."))
        session.commit()


def sync(session: Session, drive: DriveClient, claude: Claude, photo_folder: str, class_sets_folder: str,
         together=None) -> SyncReport:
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
        try:
            data = drive.export_text(item.file_id) if item.mime_type == GOOGLE_DOC_MIME else drive.download(item.file_id)
        except DriveError:
            pending += 1
            continue
        digest = hashlib.sha256(data).hexdigest()
        existing = session.scalar(select(ClassSet).where(ClassSet.drive_file_id == item.file_id))
        if existing is not None and existing.content_hash == digest:
            unchanged += 1
            continue
        if _unreadable_seen(session).get(item.file_id) == digest:
            unchanged += 1
            continue
        if budget_spent:
            pending += 1
            continue
        try:
            text = extract_text(kind_for(name), data)
        except Exception:
            text = ""
        try:
            if len(text.strip()) >= MIN_READABLE_CHARS:
                summary = summarize_class_set(claude, item.file_id, text)
            elif name.lower().endswith(".pdf") and together is not None:
                summary = summarize_scanned_set(together, item.file_id, render_pdf_pages(data))
            else:
                _remember_unreadable(session, item.file_id, digest)
                _flag_unreadable(session, item.file_id, name)
                continue
        except ScanError as exc:
            _remember_unreadable(session, item.file_id, digest)
            _flag_unreadable(session, item.file_id, name, reason=str(exc))
            continue
        except BudgetExhausted:
            budget_spent = True
            pending += 1
            continue
        except TogetherError:
            pending += 1
            continue
        except (ValueError, ValidationError) as exc:
            _remember_unreadable(session, item.file_id, digest)
            _flag_unreadable(session, item.file_id, name, reason=f"the summary could not be read: {exc}")
            continue
        upsert_class_set(session, item.file_id, digest, summary)
        summarized += 1

    session.commit()
    return SyncReport(photos_added=photos.added, photos_scored=scored.scored, class_sets_summarized=summarized,
                      class_sets_unchanged=unchanged, class_sets_pending=pending)
