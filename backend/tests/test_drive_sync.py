import io

from PIL import Image
from sqlalchemy import select

from social_app.claude import Claude
from social_app.drive import DriveFile, GOOGLE_DOC_MIME
from social_app.drive_sync import sync
from social_app.models import ClassRecord, InboxItem, Media
from tests.fakes import FakeMessages, text_reply

PHOTOS = "photos-folder"
CLASSES = "classes-folder"


def jpeg(color):
    buffer = io.BytesIO()
    Image.new("RGB", (40, 50), color).save(buffer, format="JPEG")
    return buffer.getvalue()


class FakeDrive:
    def __init__(self, folders, contents, exports=None):
        self.folders = folders
        self.contents = contents
        self.exports = exports or {}

    def list_files(self, folder_id):
        return list(self.folders.get(folder_id, []))

    def download(self, file_id):
        return self.contents[file_id]

    def export_text(self, file_id):
        return self.exports[file_id]


def make_claude(session_factory, replies):
    from social_app.claude import Claude as ClaudeClass
    api = FakeMessages(replies)
    return ClaudeClass(api, session_factory, model="m", daily_token_limit=10**9, sleep=lambda _s: None)


SCHEDULE = b"2026-12-02 6pm | Theme: Balance\n2026-13-45 9am\n"


def test_a_pass_adds_scores_and_ingests_then_skips_what_has_not_changed(session, session_factory):
    drive = FakeDrive(
        {PHOTOS: [DriveFile("p1", "mat.jpg", "image/jpeg")], CLASSES: [DriveFile("c1", "december.txt", "text/plain")]},
        {"p1": jpeg((1, 2, 3))},
        {},
    )
    drive.contents["c1"] = SCHEDULE
    claude = make_claude(session_factory, [text_reply('{"score": 7, "people_present": false, "notes": "mat"}')])
    first = sync(session, drive, claude, PHOTOS, CLASSES)
    assert (first.photos_added, first.photos_scored, first.class_sets_ingested) == (1, 1, 1)
    assert session.query(Media).one().score == 7
    assert session.query(ClassRecord).count() == 1

    second = sync(session, drive, claude, PHOTOS, CLASSES)
    assert (second.class_sets_ingested, second.class_sets_unchanged) == (0, 1)


def test_a_changed_class_set_is_ingested_again(session, session_factory):
    drive = FakeDrive({PHOTOS: [], CLASSES: [DriveFile("c1", "december.txt", "text/plain")]}, {"c1": SCHEDULE})
    claude = make_claude(session_factory, [])
    sync(session, drive, claude, PHOTOS, CLASSES)
    drive.contents["c1"] = b"2026-12-09 7pm | Theme: Flow\n"
    report = sync(session, drive, claude, PHOTOS, CLASSES)
    assert report.class_sets_ingested == 1
    assert [c.date for c in session.scalars(select(ClassRecord)).all()] == ["2026-12-09"]


def test_a_resolved_inbox_item_does_not_reappear_on_the_next_pass(session, session_factory):
    drive = FakeDrive({PHOTOS: [], CLASSES: [DriveFile("c1", "december.txt", "text/plain")]}, {"c1": SCHEDULE})
    claude = make_claude(session_factory, [])
    sync(session, drive, claude, PHOTOS, CLASSES)
    item = session.scalars(select(InboxItem)).one()
    from datetime import datetime
    item.resolved_at = datetime(2026, 12, 1)
    session.commit()
    sync(session, drive, claude, PHOTOS, CLASSES)
    assert session.query(InboxItem).filter(InboxItem.resolved_at.is_(None)).count() == 0


def test_google_docs_are_exported_as_text_and_other_files_are_ignored(session, session_factory):
    drive = FakeDrive(
        {PHOTOS: [], CLASSES: [DriveFile("d1", "Holiday schedule", GOOGLE_DOC_MIME),
                               DriveFile("x1", "notes.xlsx", "application/vnd.ms-excel")]},
        {},
        {"d1": SCHEDULE},
    )
    claude = make_claude(session_factory, [])
    report = sync(session, drive, claude, PHOTOS, CLASSES)
    assert report.class_sets_ingested == 1
    assert session.query(ClassRecord).count() == 1
