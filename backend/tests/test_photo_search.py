import json

import pytest

from social_app.class_sets import SearchError
from social_app.models import Media
from social_app.photo_search import search_photos
from tests.fakes import make_claude, text_reply


def add(session, media_id, **kwargs):
    defaults = dict(drive_file_id=f"f{media_id}", sha256=f"{media_id:064d}", width=1, height=1, score=7.0,
                    people_present=False, has_release=False, notes=f"photo {media_id}")
    defaults.update(kwargs)
    session.add(Media(id=media_id, **defaults))
    session.commit()


def test_photos_are_ranked_by_meaning_from_their_notes(session, session_factory):
    add(session, 1, notes="Mat by a sunlit window")
    add(session, 2, notes="Empty studio after class")
    reply = json.dumps({"matches": [{"id": 1, "reason": "calm morning light"}]})
    claude, api = make_claude(session_factory, [text_reply(reply)])
    hits = search_photos(session, claude, "quiet morning", 3)
    assert [(h.media_id, h.reason) for h in hits] == [(1, "calm morning light")]
    payload = json.loads(api.calls[0]["messages"][0]["content"][0]["text"])
    assert {p["id"] for p in payload["photos"]} == {1, 2}


def test_photos_that_may_not_be_published_are_never_offered(session, session_factory):
    add(session, 1)
    add(session, 2, people_present=True, has_release=False)
    add(session, 3, score=None)
    add(session, 4, people_present=True, has_release=True)
    claude, api = make_claude(session_factory, [text_reply('{"matches": []}')])
    search_photos(session, claude, "anything", 5)
    offered = {p["id"] for p in json.loads(api.calls[0]["messages"][0]["content"][0]["text"])["photos"]}
    assert offered == {1, 4}


def test_an_id_that_was_not_offered_is_dropped_and_n_is_respected(session, session_factory):
    add(session, 1)
    add(session, 2)
    reply = json.dumps({"matches": [{"id": 99, "reason": "invented"}, {"id": 1, "reason": "a"}, {"id": 2, "reason": "b"}]})
    claude, _ = make_claude(session_factory, [text_reply(reply)])
    assert [h.media_id for h in search_photos(session, claude, "x", 1)] == [1]


def test_an_empty_library_answers_without_a_model_call(session, session_factory):
    claude, api = make_claude(session_factory, [])
    assert search_photos(session, claude, "x", 3) == []
    assert api.calls == []


@pytest.mark.parametrize("intention,n", [("", 3), ("  ", 3), ("x", 0), ("x", 51)])
def test_bad_input_is_refused_before_any_call(session, session_factory, intention, n):
    add(session, 1)
    claude, api = make_claude(session_factory, [])
    with pytest.raises(SearchError):
        search_photos(session, claude, intention, n)
    assert api.calls == []
