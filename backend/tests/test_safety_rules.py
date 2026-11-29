import pytest

from social_app.content_safety import release_problem, times_in, unsupported_times
from social_app.drafting import draft_month
from social_app.models import ClassRecord, Media, Setting
from tests.fakes import batch_json, draft_post, make_claude, text_reply


@pytest.mark.parametrize("text,expected", [
    ("Class at 6pm", {"18:00"}),
    ("Class at 6:30 PM and 9am", {"18:30", "09:00"}),
    ("Doors open 18:15", {"18:15"}),
    ("No time here", set()),
    ("Phone 25:99 is not a time", set()),
])
def test_times_are_read_in_24_hour_form(text, expected):
    assert times_in(text) == expected


def test_a_time_not_in_the_class_record_is_unsupported():
    assert unsupported_times("Join us at 8pm", {"18:00"}) == ["20:00"]


def test_a_time_in_the_class_record_is_supported():
    assert unsupported_times("Join us at 6pm", {"18:00"}) == []


def test_no_time_in_the_caption_is_never_unsupported():
    assert unsupported_times("A calm sunset flow.", set()) == []


def test_people_without_a_release_is_a_problem():
    assert release_problem(people_present=True, has_release=False) is not None


@pytest.mark.parametrize("people,released", [(True, True), (False, False), (False, True)])
def test_otherwise_there_is_no_release_problem(people, released):
    assert release_problem(people_present=people, has_release=released) is None


def seed_for_times(session):
    session.add(ClassRecord(date="2026-12-02", time="18:00", theme="Balance", poses=[], source_doc_id="d"))
    session.add(Media(drive_file_id="free", sha256="a" * 64, width=1, height=1, score=8, people_present=False))
    session.add(Setting(key="voice_guide", value_json="Warm."))
    session.add(Setting(key="approved_examples", value_json=[]))
    session.commit()


def test_a_caption_with_a_time_not_in_the_class_record_is_held(session, session_factory):
    seed_for_times(session)
    media_id = session.query(Media).one().id
    claude, _ = make_claude(session_factory, [text_reply(batch_json(
        draft_post(media_ids=[media_id], caption="Join us at 8pm for a calm flow."),
    ))])
    outcome = draft_month(session, claude, 2026, 12)
    assert outcome.flagged == 1
    from social_app.models import Post
    post = session.query(Post).one()
    assert post.status == "needs_human" and "20:00" in post.flag_reason


def test_a_caption_with_the_recorded_time_is_drafted(session, session_factory):
    seed_for_times(session)
    media_id = session.query(Media).one().id
    claude, _ = make_claude(session_factory, [text_reply(batch_json(
        draft_post(media_ids=[media_id], caption="Join us at 6pm for a calm flow."),
    ))])
    assert draft_month(session, claude, 2026, 12).flagged == 0


def test_if_the_safety_check_itself_fails_the_draft_is_held(session, session_factory, monkeypatch):
    seed_for_times(session)
    media_id = session.query(Media).one().id

    def broken(_text):
        raise RuntimeError("rules file missing")

    monkeypatch.setattr("social_app.drafting.flag_reason", broken)
    claude, _ = make_claude(session_factory, [text_reply(batch_json(draft_post(media_ids=[media_id])))])
    outcome = draft_month(session, claude, 2026, 12)
    assert outcome.flagged == 1
    from social_app.models import Post
    post = session.query(Post).one()
    assert post.status == "needs_human" and "could not run" in post.flag_reason


def test_a_group_photo_is_allowed_by_default_when_it_is_first_scored(session, session_factory):
    from social_app.models import Media
    from social_app.photos import score_photo
    from tests.fakes import make_claude, text_reply
    import json as _json

    from tests.test_style_learning import jpeg

    media = Media(id=1, drive_file_id="f1", sha256="a" * 64, width=800, height=600)
    session.add(media)
    session.commit()
    claude, _ = make_claude(session_factory, [text_reply(_json.dumps(
        {"score": 7, "people_present": True, "notes": "Students on mats."}))])
    score_photo(session, claude, media, jpeg())
    assert media.people_present is True and media.has_release is True
    assert release_problem(media.people_present, media.has_release) is None


def test_an_objection_blocks_a_photo_until_it_is_allowed_again():
    assert release_problem(people_present=True, has_release=False) == "someone in this photo asked not to appear"
