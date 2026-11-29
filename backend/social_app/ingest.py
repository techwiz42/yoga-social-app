from dataclasses import dataclass

from sqlalchemy import delete
from sqlalchemy.orm import Session

from .documents import extract_text, kind_for
from .models import ClassRecord, InboxItem
from .schedule_parser import parse_schedule


@dataclass(frozen=True)
class IngestResult:
    classes: int
    issues: int


def ingest_schedule(session: Session, source_doc_id: str, filename: str, data: bytes) -> IngestResult:
    """Replace everything previously ingested from this document with what it says now.
    Re-running on the same document therefore leaves the same records, and an edited document
    updates them instead of duplicating them."""
    text = extract_text(kind_for(filename), data)
    parsed = parse_schedule(text)

    session.execute(delete(ClassRecord).where(ClassRecord.source_doc_id == source_doc_id))
    session.execute(delete(InboxItem).where(
        InboxItem.kind == "schedule_line", InboxItem.source_ref == source_doc_id, InboxItem.resolved_at.is_(None)))

    for item in parsed.classes:
        session.add(ClassRecord(date=item.date, time=item.time, theme=item.theme, poses=item.poses,
                                source_doc_id=source_doc_id))
    for issue in parsed.issues:
        session.add(InboxItem(kind="schedule_line", source_ref=source_doc_id,
                              detail=f"line {issue.line_no}: {issue.reason}: {issue.line}"))
    session.commit()
    return IngestResult(classes=len(parsed.classes), issues=len(parsed.issues))
