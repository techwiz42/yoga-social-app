import json
from datetime import timedelta

from social_app import job_lock
from social_app.db import utcnow
from social_app.meta import MetaError
from social_app.models import AuditEntry, InboxItem, Media, Post, Setting
from social_app.publishing import run_publishing


class FakePublisher:
    def __init__(self, failing=()):
        self.calls = []
        self.failing = set(failing)

    def publish(self, platform, caption, image_url, media_type=None, audio_id=None):
        self.calls.append((platform, caption, image_url, media_type))
        if platform in self.failing:
            raise MetaError(f"{platform} refused")
        return f"{platform}-{len(self.calls)}"


def image_url(post):
    return f"https://images.test/{post.media_ids[0]}.jpg"


def ensure_media(session, media_id, **kwargs):
    if session.get(Media, media_id) is None:
        session.add(Media(id=media_id, drive_file_id=f"file-{media_id}", sha256=f"{media_id:064d}",
                          width=1, height=1, **kwargs))
        session.commit()


def add_post(session, *, status="approved", platforms=("instagram",), at=None, media_ids=(1,), caption="Hello."):
    for media_id in media_ids:
        ensure_media(session, media_id)
    post = Post(status=status, platforms=list(platforms), scheduled_at=at or utcnow() - timedelta(minutes=5),
                caption=caption, hashtags=[], media_ids=list(media_ids))
    session.add(post)
    session.commit()
    return post


def test_an_approved_post_that_is_due_is_published_with_its_platform_ids(session):
    post = add_post(session, platforms=("instagram", "facebook"))
    publisher = FakePublisher()
    report = run_publishing(session, publisher, image_url, utcnow(), dry_run=False)
    session.refresh(post)
    assert (report.published, report.failed) == (1, 0)
    assert post.status == "published"
    assert post.platform_post_ids == {"instagram": "instagram-1", "facebook": "facebook-2"}
    assert publisher.calls[0][2] == "https://images.test/1.jpg"
    assert session.query(AuditEntry).filter(AuditEntry.action == "publish").count() == 1


def test_a_post_not_yet_due_waits(session):
    post = add_post(session, at=utcnow() + timedelta(hours=3))
    report = run_publishing(session, FakePublisher(), image_url, utcnow(), dry_run=False)
    session.refresh(post)
    assert report.published == 0 and post.status == "approved"


def test_an_overdue_post_goes_out_on_the_next_run(session):
    post = add_post(session, at=utcnow() - timedelta(days=2))
    report = run_publishing(session, FakePublisher(), image_url, utcnow(), dry_run=False)
    session.refresh(post)
    assert report.published == 1 and post.status == "published"


def test_only_approved_posts_are_published(session):
    draft = add_post(session, status="draft")
    held = add_post(session, status="needs_human")
    report = run_publishing(session, FakePublisher(), image_url, utcnow(), dry_run=False)
    assert report.published == 0
    session.refresh(draft), session.refresh(held)
    assert (draft.status, held.status) == ("draft", "needs_human")


def test_the_pause_stops_publishing_and_leaves_posts_approved(session):
    session.add(Setting(key="posting_paused", value_json=True))
    post = add_post(session)
    publisher = FakePublisher()
    report = run_publishing(session, publisher, image_url, utcnow(), dry_run=False)
    session.refresh(post)
    assert report.skipped == "posting is paused"
    assert publisher.calls == [] and post.status == "approved"


def test_dry_run_records_what_would_publish_and_changes_no_status(session):
    post = add_post(session)
    publisher = FakePublisher()
    run_publishing(session, publisher, image_url, utcnow(), dry_run=True)
    session.refresh(post)
    assert publisher.calls == []
    assert post.status == "approved"
    assert session.query(AuditEntry).filter(AuditEntry.action == "dry_run_publish").count() == 1


def test_a_failure_on_one_platform_fails_the_post_and_alerts_the_owner(session):
    post = add_post(session, platforms=("instagram", "facebook"))
    report = run_publishing(session, FakePublisher(failing={"facebook"}), image_url, utcnow(), dry_run=False)
    session.refresh(post)
    assert (report.published, report.failed) == (0, 1)
    assert post.status == "failed"
    assert post.platform_post_ids == {"instagram": "instagram-1"}
    assert json.loads(post.error) == {"facebook": "facebook refused"}
    assert session.query(InboxItem).filter(InboxItem.kind == "publish_failed").count() == 1


def test_a_failed_post_is_not_retried_automatically(session):
    post = add_post(session, platforms=("instagram",))
    run_publishing(session, FakePublisher(failing={"instagram"}), image_url, utcnow(), dry_run=False)
    second = FakePublisher()
    run_publishing(session, second, image_url, utcnow(), dry_run=False)
    session.refresh(post)
    assert second.calls == [] and post.status == "failed"


def test_a_post_without_media_goes_to_a_human_instead_of_publishing_blank(session):
    post = add_post(session, media_ids=())
    publisher = FakePublisher()
    run_publishing(session, publisher, image_url, utcnow(), dry_run=False)
    session.refresh(post)
    assert post.status == "needs_human" and post.flag_reason == "no media attached"
    assert publisher.calls == []


def test_one_post_per_platform_per_hour(session):
    now = utcnow()
    first = add_post(session, at=now - timedelta(minutes=30))
    second = add_post(session, at=now - timedelta(minutes=20))
    publisher = FakePublisher()
    report = run_publishing(session, publisher, image_url, now, dry_run=False)
    session.refresh(first), session.refresh(second)
    assert report.published == 1 and report.deferred == 1
    assert (first.status, second.status) == ("published", "approved")


def test_the_limit_applies_per_platform_not_across_them(session):
    now = utcnow()
    add_post(session, platforms=("instagram",), at=now - timedelta(minutes=30))
    add_post(session, platforms=("facebook",), at=now - timedelta(minutes=20))
    report = run_publishing(session, FakePublisher(), image_url, now, dry_run=False)
    assert report.published == 2 and report.deferred == 0


def test_a_busy_publishing_run_is_refused(session):
    job_lock.acquire(session, "publishing", owner="other-run")
    add_post(session)
    report = run_publishing(session, FakePublisher(), image_url, utcnow(), dry_run=False)
    assert report.skipped == "a publishing run is already in progress"
    assert session.query(Post).one().status == "approved"


def test_the_lock_is_released_after_a_run(session):
    add_post(session)
    run_publishing(session, FakePublisher(), image_url, utcnow(), dry_run=False)
    assert job_lock.acquire(session, "publishing", owner="next-run")


def test_a_meta_error_message_is_kept_on_the_post(session):
    post = add_post(session, platforms=("instagram",))
    run_publishing(session, FakePublisher(failing={"instagram"}), image_url, utcnow(), dry_run=False)
    session.refresh(post)
    assert "instagram refused" in post.error


def test_a_photo_with_people_and_no_release_is_never_published(session):
    ensure_media(session, 7, people_present=True, has_release=False)
    post = add_post(session, media_ids=(7,))
    publisher = FakePublisher()
    run_publishing(session, publisher, image_url, utcnow(), dry_run=False)
    session.refresh(post)
    assert publisher.calls == []
    assert post.status == "needs_human" and "asked not to appear" in post.flag_reason


def test_a_photo_with_people_and_a_release_is_published(session):
    ensure_media(session, 8, people_present=True, has_release=True)
    post = add_post(session, media_ids=(8,))
    run_publishing(session, FakePublisher(), image_url, utcnow(), dry_run=False)
    session.refresh(post)
    assert post.status == "published"

