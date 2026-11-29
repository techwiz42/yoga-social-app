from datetime import datetime

from social_app.models import AuditEntry, ClassRecord, Comment, Media, Post, Setting


def test_post_round_trips_its_json_fields(session):
    post = Post(
        status="approved",
        platforms=["instagram", "facebook"],
        scheduled_at=datetime(2026, 12, 2, 18, 0),
        caption="Join us on the lawn.",
        hashtags=["yoga"],
        media_ids=[1, 2],
        platform_post_ids={"instagram": "17900"},
        source_refs={"classes": [3]},
    )
    session.add(post)
    session.commit()
    session.expire_all()
    loaded = session.get(Post, post.id)
    assert loaded.platforms == ["instagram", "facebook"]
    assert loaded.platform_post_ids == {"instagram": "17900"}
    assert loaded.scheduled_at == datetime(2026, 12, 2, 18, 0)


def test_media_defaults_to_no_release(session):
    session.add(Media(drive_file_id="f1", sha256="ab" * 32, width=1080, height=1350))
    session.commit()
    media = session.query(Media).one()
    assert media.has_release is False
    assert media.people_present is False


def test_drive_file_ids_are_unique(session):
    import pytest
    from sqlalchemy.exc import IntegrityError

    session.add(Media(drive_file_id="dup", sha256="a" * 64, width=1, height=1))
    session.commit()
    session.add(Media(drive_file_id="dup", sha256="b" * 64, width=1, height=1))
    with pytest.raises(IntegrityError):
        session.commit()


def test_comment_links_to_its_post(session):
    post = Post(status="published", platforms=["instagram"], caption="x")
    session.add(post)
    session.commit()
    session.add(Comment(platform="instagram", platform_comment_id="c1", post_id=post.id, text="What time?"))
    session.commit()
    assert session.query(Comment).one().post_id == post.id


def test_settings_and_audit_entries_store_json(session):
    session.add(Setting(key="auto_approve_days", value_json=7))
    session.add(AuditEntry(actor="system", action="auto_approve", target="post:1", detail_json={"after_days": 7}))
    session.add(ClassRecord(date="2026-12-02", time="18:00", theme="Balance", poses=["tree"]))
    session.commit()
    assert session.get(Setting, "auto_approve_days").value_json == 7
    assert session.query(AuditEntry).one().detail_json == {"after_days": 7}
    assert session.query(ClassRecord).one().poses == ["tree"]
