import io
import pytest
import json

from PIL import Image
from sqlalchemy import select

from social_app.claude import BudgetExhausted
from social_app.drive import GOOGLE_DOC_MIME, DriveFile
from social_app.drive_sync import sync
from social_app.models import ClassSet, Media
from tests.fakes import make_claude, text_reply

PHOTOS = "photos-folder"
CLASSES = "classes-folder"


def jpeg(color):
    buffer = io.BytesIO()
    Image.new("RGB", (40, 50), color).save(buffer, format="JPEG")
    return buffer.getvalue()


def summary_reply(title):
    return text_reply(json.dumps({"title": title, "summary": "A calm flow.", "themes": ["balance"],
                                  "poses": ["tree"], "intentions": ["steady the mind"]}))


class FakeDrive:
    def __init__(self, folders, contents=None, exports=None):
        self.folders = folders
        self.contents = contents or {}
        self.exports = exports or {}

    def list_files(self, folder_id):
        return list(self.folders.get(folder_id, []))

    def download(self, file_id):
        return self.contents[file_id]

    def export_text(self, file_id):
        return self.exports[file_id]


def test_a_new_class_set_is_summarized_and_an_unchanged_one_is_skipped(session, session_factory):
    drive = FakeDrive({PHOTOS: [], CLASSES: [DriveFile("c1", "Balance flow.txt", "text/plain")]},
                      {"c1": b"Tree pose, then warrior."})
    claude, api = make_claude(session_factory, [summary_reply("Balance flow")])
    first = sync(session, drive, claude, PHOTOS, CLASSES)
    assert (first.class_sets_summarized, first.class_sets_pending) == (1, 0)
    row = session.scalars(select(ClassSet)).one()
    assert row.title == "Balance flow" and row.themes == ["balance"]

    second = sync(session, drive, claude, PHOTOS, CLASSES)
    assert (second.class_sets_summarized, second.class_sets_unchanged) == (0, 1)
    assert len(api.calls) == 1


def test_a_changed_class_set_is_summarized_again(session, session_factory):
    drive = FakeDrive({PHOTOS: [], CLASSES: [DriveFile("c1", "Flow.txt", "text/plain")]}, {"c1": b"Tree pose, then warrior two, then a long savasana."})
    claude, _ = make_claude(session_factory, [summary_reply("Flow"), summary_reply("Flow, revised")])
    sync(session, drive, claude, PHOTOS, CLASSES)
    drive.contents["c1"] = b"Tree pose, then half moon, then a long savasana."
    report = sync(session, drive, claude, PHOTOS, CLASSES)
    assert report.class_sets_summarized == 1
    assert session.scalars(select(ClassSet)).one().title == "Flow, revised"


def test_when_the_budget_runs_out_the_rest_wait_for_the_next_pass(session, session_factory):
    drive = FakeDrive({PHOTOS: [], CLASSES: [DriveFile("c1", "a.txt", "text/plain"), DriveFile("c2", "b.txt", "text/plain")]},
                      {"c1": b"Tree pose, then warrior two, then a long savasana.", "c2": b"Low lunge, then a gentle twist and a rest."})
    claude, _ = make_claude(session_factory, [summary_reply("A"), BudgetExhausted("used up")])
    report = sync(session, drive, claude, PHOTOS, CLASSES)
    assert (report.class_sets_summarized, report.class_sets_pending) == (1, 1)
    assert session.query(ClassSet).count() == 1


def test_google_docs_are_exported_as_text_and_other_files_are_ignored(session, session_factory):
    drive = FakeDrive(
        {PHOTOS: [], CLASSES: [DriveFile("d1", "Holiday class", GOOGLE_DOC_MIME),
                               DriveFile("x1", "notes.xlsx", "application/vnd.ms-excel")]},
        exports={"d1": b"Hip openers and a long savasana."},
    )
    claude, api = make_claude(session_factory, [summary_reply("Holiday class")])
    report = sync(session, drive, claude, PHOTOS, CLASSES)
    assert report.class_sets_summarized == 1
    assert "Hip openers" in api.calls[0]["messages"][0]["content"][0]["text"]


def test_photos_are_still_discovered_and_scored(session, session_factory):
    drive = FakeDrive({PHOTOS: [DriveFile("p1", "mat.jpg", "image/jpeg")], CLASSES: []}, {"p1": jpeg((1, 2, 3))})
    claude, _ = make_claude(session_factory, [text_reply('{"score": 6, "people_present": false, "notes": "mat"}')])
    report = sync(session, drive, claude, PHOTOS, CLASSES)
    assert (report.photos_added, report.photos_scored) == (1, 1)
    assert session.query(Media).one().score == 6


def test_a_scanned_set_with_no_text_goes_to_the_inbox_and_is_not_summarized(session, session_factory):
    from social_app.models import InboxItem

    drive = FakeDrive({PHOTOS: [], CLASSES: [DriveFile("s1", "scan.pdf", "application/pdf")]},
                      {"s1": b"%PDF-1.4 not really text"})
    claude, api = make_claude(session_factory, [])
    sync(session, drive, claude, PHOTOS, CLASSES)
    sync(session, drive, claude, PHOTOS, CLASSES)
    assert api.calls == []
    assert session.query(InboxItem).filter(InboxItem.kind == "unreadable_class_set").count() == 1


def test_a_download_that_keeps_failing_is_skipped_for_the_next_pass(session, session_factory):
    from social_app.drive import DriveError

    class Flaky(FakeDrive):
        def download(self, file_id):
            raise DriveError("the file could not be downloaded from Drive: broken pipe")

    drive = Flaky({PHOTOS: [], CLASSES: [DriveFile("c1", "flow.pdf", "application/pdf")]}, {})
    claude, api = make_claude(session_factory, [])
    report = sync(session, drive, claude, PHOTOS, CLASSES)
    assert (report.class_sets_summarized, report.class_sets_pending) == (0, 1)
    assert api.calls == []


def test_the_download_retries_before_giving_up(monkeypatch):
    import googleapiclient.http as http_module

    from social_app.drive import DriveError, GoogleDriveClient

    attempts = []

    class FailingDownloader:
        def __init__(self, buffer, request):
            attempts.append(1)
            raise OSError("broken pipe")

    monkeypatch.setattr(http_module, "MediaIoBaseDownload", FailingDownloader)
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    with pytest.raises(DriveError):
        GoogleDriveClient._fetch(lambda: object())
    assert len(attempts) == 3


def test_an_unreadable_set_is_skipped_on_later_passes_until_its_content_changes(session, session_factory):
    from datetime import datetime

    from social_app.models import InboxItem

    drive = FakeDrive({PHOTOS: [], CLASSES: [DriveFile("s1", "scan.pdf", "application/pdf")]},
                      {"s1": b"%PDF-1.4 no text"})
    claude, api = make_claude(session_factory, [])
    sync(session, drive, claude, PHOTOS, CLASSES)
    item = session.query(InboxItem).one()
    item.resolved_at = datetime(2026, 11, 29, 22, 41)
    session.commit()
    second = sync(session, drive, claude, PHOTOS, CLASSES)
    assert second.class_sets_pending == 0
    assert session.query(InboxItem).filter(InboxItem.resolved_at.is_(None)).count() == 0
    drive.contents["s1"] = b"%PDF-1.4 a different scan"
    sync(session, drive, claude, PHOTOS, CLASSES)
    assert session.query(InboxItem).filter(InboxItem.resolved_at.is_(None)).count() == 1
