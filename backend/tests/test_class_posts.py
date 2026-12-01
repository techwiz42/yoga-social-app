import json
from datetime import date, datetime

import pytest
from sqlalchemy import select

from social_app.class_posts import ClassPostError, compose, suggested_dates
from social_app.models import ClassSet, Media, Post
from tests.fakes import make_claude, text_reply

NOW = datetime(2026, 11, 28, 9, 0)


def seed(session, *, people=False, released=False, score=8.0):
    session.add(ClassSet(drive_file_id="s1", title="Morning mountain", content_hash="h", summary="Standing poses that root.",
                         themes=["grounding"], poses=["mountain", "tree"], intentions=["steady"]))
    session.add(Media(id=1, drive_file_id="f1", sha256="a" * 64, width=1, height=1, score=score,
                      people_present=people, has_release=released, notes="Mat by a window"))
    session.commit()
    return session.scalars(select(ClassSet)).one().id


def reply(caption, tags=("yoga",)):
    return text_reply(json.dumps({"caption": caption, "hashtags": list(tags)}))


def test_the_suggested_dates_are_the_next_wednesdays_and_saturdays():
    dates = suggested_dates(date(2026, 11, 28), count=4)
    assert [d.strftime("%a") for d in dates] == ["Sat", "Wed", "Sat", "Wed"]
    assert dates[0] == date(2026, 11, 28)


def test_a_class_post_is_drafted_from_the_set_at_the_chosen_time(session, session_factory):
    set_id = seed(session)
    claude, api = make_claude(session_factory, [reply("Stand tall with us on Wednesday at 6:00 PM.")])
    post = compose(session, claude, [set_id], 1, datetime(2026, 12, 2, 18, 0), NOW)
    assert post.status == "draft" and post.platforms == ["instagram"]
    assert post.source_refs["batch"] == "2026-12" and post.source_refs["class_date"] == "2026-12-02"
    assert post.scheduled_at is None  # no publish date until one is set on review
    payload = json.loads(api.calls[0]["messages"][0]["content"][0]["text"])
    assert payload["classes"][0]["title"] == "Morning mountain" and payload["time"] == "6:00 PM"
    assert payload["date"] == "Wednesday, December 2, 2026"


def test_a_caption_with_a_different_time_is_held_for_a_human(session, session_factory):
    set_id = seed(session)
    claude, _ = make_claude(session_factory, [reply("Join us at 8:00 PM.")])
    post = compose(session, claude, [set_id], 1, datetime(2026, 12, 2, 18, 0), NOW)
    assert post.status == "needs_human" and "20:00" in post.flag_reason


def test_a_health_claim_is_held_for_a_human(session, session_factory):
    set_id = seed(session)
    claude, _ = make_claude(session_factory, [reply("This class will heal your back.")])
    assert compose(session, claude, [set_id], 1, datetime(2026, 12, 2, 18, 0), NOW).status == "needs_human"


def test_a_photo_with_people_and_no_release_is_refused_before_any_model_call(session, session_factory):
    set_id = seed(session, people=True, released=False)
    claude, api = make_claude(session_factory, [])
    with pytest.raises(ClassPostError, match="asked not to appear"):
        compose(session, claude, [set_id], 1, datetime(2026, 12, 2, 18, 0), NOW)
    assert api.calls == []


def test_an_unreviewed_photo_is_refused(session, session_factory):
    set_id = seed(session, score=None)
    claude, _ = make_claude(session_factory, [])
    with pytest.raises(ClassPostError, match="not been reviewed"):
        compose(session, claude, [set_id], 1, datetime(2026, 12, 2, 18, 0), NOW)


def test_a_time_that_has_passed_is_refused(session, session_factory):
    set_id = seed(session)
    claude, api = make_claude(session_factory, [])
    with pytest.raises(ClassPostError, match="already passed"):
        compose(session, claude, [set_id], 1, datetime(2026, 11, 1, 18, 0), NOW)
    assert api.calls == []


def test_a_substitution_on_any_day_is_allowed(session, session_factory):
    set_id = seed(session)
    claude, _ = make_claude(session_factory, [reply("A calm Monday practice.")])
    post = compose(session, claude, [set_id], 1, datetime(2026, 12, 7, 18, 0), NOW)
    assert post.source_refs["class_date"] == "2026-12-07"


def test_a_single_post_is_a_draft_with_its_own_caption_and_never_counts_as_a_month(session):
    from datetime import datetime, timedelta

    from social_app.class_posts import SINGLE_BATCH, compose_single
    from social_app.models import Media, Post

    session.add(Media(id=60, drive_file_id="upload:x.jpg", sha256="g" * 64, width=800, height=600, score=7.0,
                      people_present=False, has_release=False))
    session.commit()
    when = datetime(2026, 12, 20, 9, 0)
    post = compose_single(session, 60, "Come as you are.", ["#yoga"], when, when - timedelta(days=1))
    assert post.status == "draft" and post.caption == "Come as you are." and post.hashtags == ["yoga"]
    assert post.source_refs["batch"] == SINGLE_BATCH
    assert session.get(Post, post.id).media_ids == [60]


def test_a_single_post_with_a_health_claim_is_held_for_a_human(session):
    from datetime import datetime, timedelta

    from social_app.class_posts import compose_single
    from social_app.models import Media

    session.add(Media(id=61, drive_file_id="upload:y.jpg", sha256="h" * 64, width=800, height=600, score=7.0,
                      people_present=False, has_release=False))
    session.commit()
    when = datetime(2026, 12, 20, 9, 0)
    post = compose_single(session, 61, "This class will heal your back.", [], when, when - timedelta(days=1))
    assert post.status == "needs_human" and post.flag_reason


def test_the_class_writer_gets_the_voice_guide_and_not_the_class_specifics(session, session_factory):
    import json as _json

    from social_app.class_posts import compose
    from social_app.db import utcnow
    from social_app.models import ClassSet, Media, Setting
    from social_app.prompts import ACTIVE_VERSIONS

    session.add(Setting(key="voice_guide", value_json="Warm and short. No kriya names."))
    session.add(ClassSet(id=3, drive_file_id="cs3", title="Evening Flow", content_hash="h" * 64,
                         summary="A gentle evening class.", themes=["balance"], poses=["Tree pose"],
                         intentions=["calm"], summarized_at=utcnow()))
    session.add(Media(id=20, drive_file_id="f20", sha256="k" * 64, width=800, height=600, score=7.0,
                      people_present=False, has_release=False, notes="Mats on a wood floor."))
    session.commit()
    claude, api = make_claude(session_factory, [text_reply('{"caption": "Come as you are.", "hashtags": ["yoga"]}')])
    compose(session, claude, [3], 20, datetime(2026, 12, 2, 17, 0), datetime(2026, 11, 1))
    payload = _json.loads(api.calls[0]["messages"][0]["content"][0]["text"])
    assert payload["voice_guide"] == "Warm and short. No kriya names."
    assert all("poses" not in c and "themes" not in c for c in payload["classes"])
    assert ACTIVE_VERSIONS["compose_class_post"] == "v2"


def test_a_class_caption_reply_without_json_is_asked_again(session, session_factory):
    from social_app.class_posts import compose
    from social_app.db import utcnow
    from social_app.models import ClassSet, Media

    session.add(ClassSet(id=4, drive_file_id="cs4", title="Evening Flow", content_hash="m" * 64, summary="Gentle.",
                         themes=[], poses=[], intentions=[], summarized_at=utcnow()))
    session.add(Media(id=21, drive_file_id="f21", sha256="n" * 64, width=800, height=600, score=7.0,
                      people_present=False, has_release=False, notes="Mats."))
    session.commit()
    claude, api = make_claude(session_factory, [
        text_reply("Here is a caption for the class."),
        text_reply('{"caption": "Come as you are.", "hashtags": ["yoga"]}'),
    ])
    post = compose(session, claude, [4], 21, datetime(2026, 12, 2, 18, 0), datetime(2026, 11, 1))
    assert post.caption == "Come as you are." and len(api.calls) == 2


def test_a_post_can_use_several_class_sets_and_its_publish_date_is_separate_from_the_class_date(session, session_factory):
    from social_app.class_posts import compose, set_publish_date
    from social_app.db import utcnow
    from social_app.models import ClassSet, Media

    for set_id, title in ((31, "Balance"), (32, "Breath")):
        session.add(ClassSet(id=set_id, drive_file_id=f"cs{set_id}", title=title, content_hash=str(set_id) * 64,
                             summary=f"About {title.lower()}.", themes=[], poses=[], intentions=[],
                             summarized_at=utcnow()))
    session.add(Media(id=31, drive_file_id="f31", sha256="p" * 64, width=800, height=600, score=7.0,
                      people_present=False, has_release=False, notes="Mats."))
    session.commit()
    claude, api = make_claude(session_factory, [text_reply('{"caption": "Come as you are.", "hashtags": ["yoga"]}')])
    post = compose(session, claude, [31, 32], 31, datetime(2026, 12, 2, 18, 0), datetime(2026, 11, 1))
    payload = json.loads(api.calls[0]["messages"][0]["content"][0]["text"])
    assert [c["title"] for c in payload["classes"]] == ["Balance", "Breath"]
    assert post.source_refs["class_set_ids"] == [31, 32]
    set_publish_date(session, post, datetime(2026, 11, 20, 9, 0), "owner")
    assert post.scheduled_at == datetime(2026, 11, 20, 17, 0)
    assert post.source_refs["class_date"] == "2026-12-02"


def test_a_text_draft_keeps_the_web_address_exactly_as_typed(session, session_factory):
    from social_app.class_posts import compose_from_text
    from social_app.db import utcnow
    from social_app.models import Media

    session.add(Media(id=41, drive_file_id="f41", sha256="t" * 64, width=800, height=600, score=7.0,
                      people_present=False, has_release=False, notes="Mats."))
    session.commit()
    claude, api = make_claude(session_factory, [text_reply('{"caption": "A workshop for mopey mopes. Come sit with us.", "hashtags": ["workshop"]}')])
    post = compose_from_text(session, claude, "a workshop for mopey mopes at https://mopey.mopes.com", 41,
                             datetime(2026, 12, 9, 18, 0), datetime(2026, 11, 1))
    assert "https://mopey.mopes.com" in post.caption
    assert post.status == "draft" and post.scheduled_at is None
    assert post.source_refs["kind"] == "text" and post.source_refs["class_set_ids"] == []


def test_a_text_draft_that_states_another_time_is_held(session, session_factory):
    from social_app.class_posts import compose_from_text
    from social_app.models import Media

    session.add(Media(id=42, drive_file_id="f42", sha256="u" * 64, width=800, height=600, score=7.0,
                      people_present=False, has_release=False, notes="Mats."))
    session.commit()
    claude, _ = make_claude(session_factory, [text_reply('{"caption": "Join us at 7:30 PM.", "hashtags": []}')])
    post = compose_from_text(session, claude, "a workshop", 42, datetime(2026, 12, 9, 18, 0), datetime(2026, 11, 1))
    assert post.status == "needs_human" and "19:30" in post.flag_reason


def test_a_post_without_an_event_time_carries_no_event_date_or_time(session, session_factory):
    from social_app.class_posts import compose_from_text
    from social_app.models import Media

    session.add(Media(id=43, drive_file_id="f43", sha256="v" * 64, width=800, height=600, score=7.0,
                      people_present=False, has_release=False, notes="Mats."))
    session.commit()
    claude, api = make_claude(session_factory, [text_reply('{"caption": "A workshop. Come sit with us.", "hashtags": []}')])
    post = compose_from_text(session, claude, "a workshop for mopey mopes", 43, None, datetime(2026, 11, 1))
    payload = json.loads(api.calls[0]["messages"][0]["content"][0]["text"])
    assert "date" not in payload and "time" not in payload
    assert post.source_refs["class_date"] is None and post.status == "draft"
