from sqlalchemy import select

from social_app.ingest import ingest_schedule
from social_app.models import ClassRecord, InboxItem

SCHEDULE = b"""December schedule
2026-12-02 6pm | Theme: Balance | Poses: tree, warrior II
2026-12-04 9am | Poses: cat, cow
2026-13-45 6pm | Theme: Mystery
"""


def test_each_dated_line_becomes_one_class_record(session):
    result = ingest_schedule(session, "doc-1", "schedule.txt", SCHEDULE)
    assert result.classes == 2
    rows = session.scalars(select(ClassRecord).order_by(ClassRecord.date)).all()
    assert [(r.date, r.time, r.theme) for r in rows] == [("2026-12-02", "18:00", "Balance"), ("2026-12-04", "09:00", None)]


def test_unreadable_lines_go_to_the_inbox(session):
    ingest_schedule(session, "doc-1", "schedule.txt", SCHEDULE)
    items = session.scalars(select(InboxItem)).all()
    assert len(items) == 1
    assert items[0].kind == "schedule_line"
    assert "line 4" in items[0].detail


def test_ingesting_the_same_document_twice_leaves_the_same_records(session):
    ingest_schedule(session, "doc-1", "schedule.txt", SCHEDULE)
    ingest_schedule(session, "doc-1", "schedule.txt", SCHEDULE)
    assert session.query(ClassRecord).count() == 2
    assert session.query(InboxItem).filter(InboxItem.resolved_at.is_(None)).count() == 1


def test_an_edited_document_replaces_what_it_said_before(session):
    ingest_schedule(session, "doc-1", "schedule.txt", SCHEDULE)
    ingest_schedule(session, "doc-1", "schedule.txt", b"2026-12-09 7pm | Theme: Flow\n")
    rows = session.scalars(select(ClassRecord)).all()
    assert [(r.date, r.theme) for r in rows] == [("2026-12-09", "Flow")]
    assert session.query(InboxItem).count() == 0


def test_two_documents_do_not_overwrite_each_other(session):
    ingest_schedule(session, "doc-1", "schedule.txt", SCHEDULE)
    ingest_schedule(session, "doc-2", "other.txt", b"2026-12-11 6pm\n")
    assert session.query(ClassRecord).count() == 3


def test_an_unsupported_file_is_refused_and_nothing_is_written(session):
    import pytest

    with pytest.raises(ValueError):
        ingest_schedule(session, "doc-3", "photo.jpg", b"\xff\xd8")
    assert session.query(ClassRecord).count() == 0
