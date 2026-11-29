from datetime import timedelta

import pytest
from sqlalchemy import select

from social_app import job_lock
from social_app.comments import IncomingComment, run_triage
from social_app.db import utcnow
from social_app.models import AuditEntry, Comment, InboxItem, Post, Setting

TEMPLATES = {
    "class_times": "Our class times are on the studio page.",
    "thanks": "Thank you, we are glad you came.",
}


class FakeComments:
    def __init__(self, comments=None, fail_on=()):
        self.comments = comments or {}
        self.replies = []
        self.fail_on = set(fail_on)

    def list_comments(self, platform, platform_post_id):
        return list(self.comments.get((platform, platform_post_id), []))

    def reply(self, platform, platform_comment_id, text):
        if platform_comment_id in self.fail_on:
            raise RuntimeError("Meta refused the reply")
        self.replies.append((platform, platform_comment_id, text))


def seed(session, *, posts=1, templates=TEMPLATES):
    session.add(Setting(key="reply_templates", value_json=templates))
    for n in range(posts):
        session.add(Post(status="published", platforms=["instagram"], caption="x", hashtags=[], media_ids=[1],
                         platform_post_ids={"instagram": f"ig-post-{n}"}))
    session.commit()


def comment(n, text):
    return IncomingComment(platform_comment_id=f"c{n}", author=f"user{n}", text=text)


def test_routine_and_praise_replies_are_posted_and_recorded(session):
    seed(session)
    client = FakeComments({("instagram", "ig-post-0"): [
        comment(1, "What time is class tomorrow?"),
        comment(2, "Thank you, this was lovely!"),
    ]})
    counts = run_triage(session, client, utcnow(), paused=False)
    assert counts["replied"] == 2
    assert client.replies == [
        ("instagram", "c1", TEMPLATES["class_times"]),
        ("instagram", "c2", TEMPLATES["thanks"]),
    ]
    rows = session.scalars(select(Comment).order_by(Comment.id)).all()
    assert [r.reply_status for r in rows] == ["posted", "posted"]
    assert session.query(AuditEntry).filter(AuditEntry.action == "auto_reply").count() == 2


def test_needs_human_comments_get_no_reply_and_appear_in_the_inbox(session):
    seed(session)
    client = FakeComments({("instagram", "ig-post-0"): [comment(1, "My back hurt, is this safe?")]})
    counts = run_triage(session, client, utcnow(), paused=False)
    assert counts["to_owner"] == 1 and client.replies == []
    assert session.query(InboxItem).filter(InboxItem.kind == "comment").count() == 1


def test_a_comment_is_only_processed_once(session):
    seed(session)
    client = FakeComments({("instagram", "ig-post-0"): [comment(1, "What time is class?")]})
    run_triage(session, client, utcnow(), paused=False)
    counts = run_triage(session, client, utcnow(), paused=False)
    assert counts["new"] == 0
    assert len(client.replies) == 1


def test_no_more_than_three_auto_replies_in_an_hour(session):
    seed(session)
    now = utcnow()
    client = FakeComments({("instagram", "ig-post-0"): [comment(n, "What time is class?") for n in range(1, 6)]})
    first = run_triage(session, client, now, paused=False)
    assert first["replied"] == 3
    later = run_triage(session, client, now + timedelta(minutes=30), paused=False)
    assert later["replied"] == 0
    after_the_hour = run_triage(session, client, now + timedelta(hours=1, minutes=1), paused=False)
    assert after_the_hour["replied"] == 2


def test_while_paused_comments_are_classified_but_no_reply_is_posted(session):
    seed(session)
    client = FakeComments({("instagram", "ig-post-0"): [comment(1, "What time is class?")]})
    counts = run_triage(session, client, utcnow(), paused=True)
    assert counts["queued"] == 1 and client.replies == []
    row = session.scalars(select(Comment)).one()
    assert row.reply_status == "queued"
    run_triage(session, client, utcnow(), paused=False)
    assert len(client.replies) == 1


def test_a_topic_without_an_approved_template_goes_to_the_owner(session):
    seed(session, templates={"thanks": "Thank you!"})
    client = FakeComments({("instagram", "ig-post-0"): [comment(1, "What time is class?")]})
    counts = run_triage(session, client, utcnow(), paused=False)
    assert counts["to_owner"] == 1 and client.replies == []
    assert "no approved reply" in session.scalars(select(InboxItem.detail)).one()


def test_a_failed_reply_is_recorded_and_the_owner_is_told(session):
    seed(session)
    client = FakeComments({("instagram", "ig-post-0"): [comment(1, "What time is class?")]}, fail_on={"c1"})
    counts = run_triage(session, client, utcnow(), paused=False)
    assert counts["failed"] == 1
    assert session.scalars(select(Comment)).one().reply_status == "failed"
    assert "Meta refused" in session.scalars(select(InboxItem.detail)).one()


def test_only_recently_published_posts_are_checked(session):
    session.add(Setting(key="reply_templates", value_json=TEMPLATES))
    old = Post(status="published", platforms=["instagram"], caption="x", hashtags=[], media_ids=[1],
               platform_post_ids={"instagram": "old"})
    session.add(old)
    session.commit()
    old.updated_at = utcnow() - timedelta(days=30)
    session.commit()
    client = FakeComments({("instagram", "old"): [comment(1, "What time is class?")]})
    counts = run_triage(session, client, utcnow(), paused=False)
    assert counts["new"] == 0


def test_a_busy_comments_run_is_refused(session):
    seed(session)
    job_lock.acquire(session, "comments", owner="other")
    counts = run_triage(session, FakeComments(), utcnow(), paused=False)
    assert counts == {"skipped": 1}


def test_the_reply_limit_counts_replies_from_the_last_hour_only(session):
    seed(session)
    now = utcnow()
    for n in range(3):
        session.add(Comment(platform="instagram", platform_comment_id=f"old{n}", post_id=1, text="x",
                            reply_status="posted", replied_at=now - timedelta(minutes=10)))
    session.commit()
    client = FakeComments({("instagram", "ig-post-0"): [comment(9, "What time is class?")]})
    assert run_triage(session, client, now, paused=False)["replied"] == 0
