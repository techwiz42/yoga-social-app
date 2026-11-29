import io
import json
from datetime import datetime

import httpx
from PIL import Image
from sqlalchemy import select

from social_app.meta import MetaClient
from social_app.models import Setting
from social_app.style_learning import learn_style, style_notes
from tests.fakes import FakeMessages, make_claude, text_reply

NOW = datetime(2026, 11, 29, 20, 0)


def jpeg():
    buffer = io.BytesIO()
    Image.new("RGB", (60, 75), (120, 160, 140)).save(buffer, format="JPEG")
    return buffer.getvalue()


class FakeTogether:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def complete(self, **kwargs):
        self.calls.append(kwargs)
        return type("R", (), {"text": self.reply})()


def test_the_accounts_own_posts_are_read_across_pages():
    def handler(request):
        if "after=next" in str(request.url):
            return httpx.Response(200, json={"data": [{"id": "2", "caption": "b"}]})
        return httpx.Response(200, json={"data": [{"id": "1", "caption": "a"}],
                                         "paging": {"next": "https://graph.instagram.com/v25.0/17841/media?after=next"}})

    client = MetaClient(httpx.Client(transport=httpx.MockTransport(handler)), graph_version="v25.0", token="t",
                        ig_user_id="17841")
    assert [p["id"] for p in client.list_media(40)] == ["1", "2"]


def test_style_is_learned_from_captions_and_photos_and_kept_as_notes(session, session_factory):
    posts = [
        {"id": "1", "caption": "Breathe in, let the shoulders go.", "media_type": "IMAGE",
         "media_url": "https://cdn.test/1.jpg"},
        {"id": "2", "caption": "Slow mornings on the mat.", "media_type": "VIDEO", "media_url": None},
    ]
    http = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, content=jpeg(), headers={"content-type": "image/jpeg"})))
    claude, api = make_claude(session_factory, [text_reply(json.dumps({
        "voice": "Calm and short. Invites rather than instructs.", "favourite_phrases": ["let the shoulders go"]}))])
    together = FakeTogether(json.dumps({"style": "Soft green light, mats in frame.",
                                        "typography": "Lowercase sans-serif, white, bottom left.",
                                        "prefers": ["daylight"], "avoids": ["crowded shots"]}))
    learned = learn_style(session, http, claude, together, posts, NOW)
    assert learned["photos_read"] == 1 and learned["posts_read"] == 2
    assert "let the shoulders go" in json.dumps(api.calls[0]["messages"])
    assert len(together.calls) == 1
    notes = style_notes(session)
    assert "Calm and short" in notes and "Soft green light" in notes and "crowded shots" in notes
    assert "Lowercase sans-serif" in notes


def test_nothing_is_learned_from_an_account_with_no_posts(session, session_factory):
    claude, api = make_claude(session_factory, [])
    together = FakeTogether("{}")
    learned = learn_style(session, httpx.Client(), claude, together, [], NOW)
    assert learned["posts_read"] == 0
    assert api.calls == [] and together.calls == []


def test_learning_replaces_the_previous_notes(session, session_factory):
    claude, _ = make_claude(session_factory, [text_reply(json.dumps({"voice": "First.", "favourite_phrases": []})),
                                              text_reply(json.dumps({"voice": "Second.", "favourite_phrases": []}))])
    together = FakeTogether("{}")
    posts = [{"id": "1", "caption": "hello", "media_type": "VIDEO", "media_url": None}]
    learn_style(session, httpx.Client(), claude, together, posts, NOW)
    learn_style(session, httpx.Client(), claude, together, posts, NOW)
    assert len(session.scalars(select(Setting).where(Setting.key == "learned_style")).all()) == 1
    assert "Second." in style_notes(session) and "First." not in style_notes(session)


def test_drafting_receives_the_learned_style(session, session_factory):
    from social_app.drafting import _payload
    from social_app.models import ClassRecord

    session.add(Setting(key="voice_guide", value_json="Warm."))
    session.add(Setting(key="approved_examples", value_json=[]))
    session.add(Setting(key="learned_style", value_json={"voice": "Plain and kind.", "look": "", "favourite_phrases": [],
                                                         "prefers": [], "avoids": []}))
    session.add(ClassRecord(date="2026-12-02", time="18:00", theme=None, poses=[], source_doc_id="d"))
    session.commit()
    payload, _, _ = _payload(session, 2026, 12)
    assert "Plain and kind." in payload["learned_style"]


def test_a_prose_answer_from_the_model_is_kept_as_the_description(session, session_factory):
    claude, _ = make_claude(session_factory, [text_reply("Warm, short sentences that invite people to come along.")])
    together = FakeTogether("{}")
    posts = [{"id": "1", "caption": "hello", "media_type": "VIDEO", "media_url": None}]
    learned = learn_style(session, httpx.Client(), claude, together, posts, NOW)
    assert learned["voice"] == "Warm, short sentences that invite people to come along."


def test_a_failed_photo_reading_keeps_the_tone_and_does_not_fail_the_review(session, session_factory):
    from social_app.together import TogetherError

    class Failing:
        def complete(self, **kwargs):
            raise TogetherError("every TogetherAI model failed")

    claude, _ = make_claude(session_factory, [text_reply(json.dumps({"voice": "Plain and kind.", "favourite_phrases": []}))])
    posts = [{"id": "1", "caption": "hello", "media_type": "IMAGE", "media_url": "https://cdn.test/1.jpg"}]
    http = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, content=jpeg(), headers={"content-type": "image/jpeg"})))
    learned = learn_style(session, http, claude, Failing(), posts, NOW)
    assert learned["voice"] == "Plain and kind." and learned["photos_read"] == 0


def test_photos_that_fit_the_look_come_first_and_poor_fits_are_left_out():
    from social_app.models import Media
    from social_app.style_learning import styled_photos

    def photo(id, fit, score=5.0):
        return Media(id=id, drive_file_id=f"f{id}", sha256="a" * 64, width=1, height=1, score=score, style_fit=fit)

    chosen = styled_photos([photo(1, 3.0), photo(2, 8.0), photo(3, 6.0), photo(4, None)], minimum=2)
    assert [m.id for m in chosen] == [2, 3, 4]


def test_drafting_always_keeps_a_real_choice_of_the_best_fitting_photos():
    from social_app.models import Media
    from social_app.style_learning import styled_photos

    photos = [Media(id=i, drive_file_id=f"f{i}", sha256="a" * 64, width=1, height=1, score=5.0,
                    style_fit=float(i)) for i in range(1, 11)]
    chosen = styled_photos(photos)
    assert [m.id for m in chosen] == [10, 9, 8, 7, 6, 5, 4, 3]


def test_every_photo_that_may_be_drafted_is_scored_against_the_look(session, session_factory):
    from social_app.models import Media
    from social_app.style_learning import score_styles

    session.add(Setting(key="learned_style", value_json={"look": "Warm natural light.", "examples": []}))
    session.add(Media(id=1, drive_file_id="f1", sha256="a" * 64, width=800, height=600, score=6.0))
    session.add(Media(id=2, drive_file_id="f2", sha256="b" * 64, width=800, height=600, score=6.0,
                      people_present=True, has_release=False))
    session.commit()
    together = FakeTogether('{"score": 8, "reason": "A calm, candid studio photo."}')

    class Drive:
        def download(self, file_id):
            return jpeg()

    result = score_styles(session, together, Drive())
    assert result == {"scored": 1, "failed": 0}
    photo = session.get(Media, 1)
    assert photo.style_fit == 8.0 and photo.style_note == "A calm, candid studio photo."
    assert session.get(Media, 2).style_fit is None
