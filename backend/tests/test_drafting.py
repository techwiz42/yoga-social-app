import pytest
from sqlalchemy import select

from social_app import job_lock
from social_app.drafting import DraftRejected, MissingSetting, draft_month
from social_app.models import AuditEntry, ClassRecord, Media, Post, Setting
from tests.fakes import batch_json, draft_post, make_claude, text_reply


def seed(session, *, voice=True):
    session.add(ClassRecord(date="2026-12-02", time="18:00", theme="Balance", poses=["tree"], source_doc_id="d1"))
    session.add(ClassRecord(date="2026-12-04", time="09:00", theme=None, poses=[], source_doc_id="d1"))
    session.add(Media(drive_file_id="free", sha256="a" * 64, width=1, height=1, score=8, people_present=False))
    session.add(Media(drive_file_id="people-released", sha256="b" * 64, width=1, height=1, score=9,
                      people_present=True, has_release=True))
    session.add(Media(drive_file_id="people-unreleased", sha256="c" * 64, width=1, height=1, score=10,
                      people_present=True, has_release=False))
    if voice:
        session.add(Setting(key="voice_guide", value_json="Warm, calm, short sentences."))
    session.add(Setting(key="approved_examples", value_json=["An earlier caption."]))
    session.commit()


def media_ids(session):
    return {m.drive_file_id: m.id for m in session.scalars(select(Media))}


def test_a_month_is_drafted_from_classes_and_only_eligible_photos(session, session_factory):
    seed(session)
    ids = media_ids(session)
    reply = batch_json(
        draft_post(media_ids=[ids["free"]]),
        draft_post(media_ids=[ids["people-released"]], scheduled_at="2026-12-03T17:00:00-08:00",
                   caption="A recap of Tuesday's flow.", post_type="class_recap", class_date="2026-12-02"),
    )
    claude, api = make_claude(session_factory, [text_reply(reply)])
    outcome = draft_month(session, claude, 2026, 12)
    assert (outcome.created, outcome.flagged, outcome.already_drafted) == (2, 0, False)
    posts = session.scalars(select(Post).order_by(Post.id)).all()
    assert all(p.status == "draft" for p in posts)
    assert posts[0].source_refs["batch"] == "2026-12"
    assert posts[1].source_refs["post_type"] == "class_recap"


def test_the_model_sees_the_class_list_and_the_voice_guide(session, session_factory):
    seed(session)
    claude, api = make_claude(session_factory, [text_reply(batch_json(draft_post(media_ids=[media_ids(session)["free"]])))])
    draft_month(session, claude, 2026, 12)
    payload = api.calls[0]["messages"][0]["content"][0]["text"]
    assert '"Balance"' in payload and "Warm, calm" in payload and "An earlier caption." in payload
    assert "people-unreleased" not in payload


def test_a_flagged_caption_is_held_for_a_human_not_drafted(session, session_factory):
    seed(session)
    ids = media_ids(session)
    claude, _ = make_claude(session_factory, [text_reply(batch_json(
        draft_post(media_ids=[ids["free"]], caption="This class will heal your back."),
    ))])
    outcome = draft_month(session, claude, 2026, 12)
    assert outcome.flagged == 1
    post = session.scalars(select(Post)).one()
    assert post.status == "needs_human"
    assert "heal" in post.flag_reason


def test_a_photo_that_was_not_eligible_rejects_the_whole_batch(session, session_factory):
    seed(session)
    ids = media_ids(session)
    claude, _ = make_claude(session_factory, [text_reply(batch_json(
        draft_post(media_ids=[ids["free"]]),
        draft_post(media_ids=[ids["people-unreleased"]]),
    ))])
    with pytest.raises(DraftRejected, match="not an eligible photo"):
        draft_month(session, claude, 2026, 12)
    assert session.query(Post).count() == 0


def test_a_post_scheduled_outside_the_month_rejects_the_batch(session, session_factory):
    seed(session)
    ids = media_ids(session)
    claude, _ = make_claude(session_factory, [text_reply(batch_json(
        draft_post(media_ids=[ids["free"]], scheduled_at="2027-01-03T17:00:00-08:00"),
    ))])
    with pytest.raises(DraftRejected, match="outside 2026-12"):
        draft_month(session, claude, 2026, 12)
    assert session.query(Post).count() == 0


def test_a_reply_that_is_not_the_expected_shape_saves_nothing(session, session_factory):
    seed(session)
    claude, _ = make_claude(session_factory, [text_reply("Sure! Here are some posts...")])
    with pytest.raises(DraftRejected, match="no JSON"):
        draft_month(session, claude, 2026, 12)
    assert session.query(Post).count() == 0


def test_a_reply_missing_a_required_field_saves_nothing(session, session_factory):
    seed(session)
    bad = draft_post()
    del bad["caption"]
    claude, _ = make_claude(session_factory, [text_reply(batch_json(bad))])
    with pytest.raises(DraftRejected):
        draft_month(session, claude, 2026, 12)
    assert session.query(Post).count() == 0


def test_drafting_the_same_month_twice_makes_one_batch(session, session_factory):
    seed(session)
    ids = media_ids(session)
    claude, api = make_claude(session_factory, [text_reply(batch_json(draft_post(media_ids=[ids["free"]])))])
    first = draft_month(session, claude, 2026, 12)
    second = draft_month(session, claude, 2026, 12)
    assert first.created == 1
    assert second.already_drafted is True
    assert len(api.calls) == 1
    assert session.query(Post).count() == 1


def test_a_missing_voice_guide_stops_before_any_model_call(session, session_factory):
    seed(session, voice=False)
    claude, api = make_claude(session_factory, [])
    with pytest.raises(MissingSetting, match="voice_guide"):
        draft_month(session, claude, 2026, 12)
    assert api.calls == []


def test_a_busy_drafting_run_is_refused(session, session_factory):
    seed(session)
    assert job_lock.acquire(session, "drafting", owner="someone-else")
    claude, api = make_claude(session_factory, [])
    with pytest.raises(RuntimeError, match="already in progress"):
        draft_month(session, claude, 2026, 12)
    assert api.calls == []


def test_the_batch_is_audited(session, session_factory):
    seed(session)
    ids = media_ids(session)
    claude, _ = make_claude(session_factory, [text_reply(batch_json(draft_post(media_ids=[ids["free"]])))])
    draft_month(session, claude, 2026, 12)
    entry = session.scalars(select(AuditEntry).where(AuditEntry.action == "draft_batch")).one()
    assert entry.detail_json == {"created": 1, "flagged": 0, "prompt_version": "v1"}


def test_drafting_runs_without_approved_examples(session, session_factory):
    from social_app.drafting import _payload

    session.add(Setting(key="voice_guide", value_json="Warm and short."))
    session.commit()
    payload, _, _ = _payload(session, 2026, 12)
    assert payload["approved_examples"] == []
