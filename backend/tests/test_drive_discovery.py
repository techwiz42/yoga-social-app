import io

from PIL import Image
from sqlalchemy import select

from social_app.drive import READONLY_SCOPE, DriveFile, discover_photos
from social_app.models import Media


def png(color, size=(40, 50)):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


class FakeDrive:
    def __init__(self, files, contents):
        self.files = files
        self.contents = contents
        self.downloads = []

    def list_files(self, folder_id):
        return list(self.files)

    def download(self, file_id):
        self.downloads.append(file_id)
        return self.contents[file_id]


def test_only_the_readonly_scope_is_requested():
    assert READONLY_SCOPE == "https://www.googleapis.com/auth/drive.readonly"


def test_new_images_become_media_records_with_their_size(session):
    drive = FakeDrive(
        [DriveFile("a", "sunrise.png", "image/png")],
        {"a": png((200, 100, 50), size=(40, 50))},
    )
    result = discover_photos(session, drive, "folder")
    assert result.added == 1
    media = session.scalars(select(Media)).one()
    assert (media.drive_file_id, media.width, media.height, media.has_release) == ("a", 40, 50, False)


def test_non_images_are_skipped_and_not_downloaded(session):
    drive = FakeDrive(
        [DriveFile("d", "notes.pdf", "application/pdf")],
        {"d": b"%PDF"},
    )
    result = discover_photos(session, drive, "folder")
    assert result.skipped_non_images == 1
    assert drive.downloads == []


def test_the_same_bytes_under_another_name_are_recorded_once(session):
    same = png((10, 20, 30))
    drive = FakeDrive(
        [DriveFile("a", "one.png", "image/png"), DriveFile("b", "copy-of-one.png", "image/png")],
        {"a": same, "b": same},
    )
    result = discover_photos(session, drive, "folder")
    assert (result.added, result.duplicates) == (1, 1)
    assert session.query(Media).count() == 1


def test_a_known_file_is_not_downloaded_again(session):
    contents = {"a": png((1, 2, 3))}
    drive = FakeDrive([DriveFile("a", "one.png", "image/png")], contents)
    discover_photos(session, drive, "folder")
    drive.downloads.clear()
    result = discover_photos(session, drive, "folder")
    assert result.added == 0
    assert drive.downloads == []


def test_a_new_photo_is_picked_up_on_the_next_run(session):
    drive = FakeDrive([DriveFile("a", "one.png", "image/png")], {"a": png((1, 2, 3)), "b": png((9, 9, 9))})
    discover_photos(session, drive, "folder")
    drive.files.append(DriveFile("b", "two.png", "image/png"))
    result = discover_photos(session, drive, "folder")
    assert result.added == 1
    assert session.query(Media).count() == 2
