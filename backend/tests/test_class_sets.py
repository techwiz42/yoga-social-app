import json

import pytest

from social_app.class_sets import SearchError, search, summarize_class_set, upsert_class_set, SetSummary
from social_app.models import ClassSet
from tests.fakes import make_claude, text_reply


def add_set(session, drive_file_id, title, summary, themes=(), intentions=()):
    upsert_class_set(session, drive_file_id, f"hash-{drive_file_id}", SetSummary(
        title=title, summary=summary, themes=list(themes), poses=[], intentions=list(intentions)))


def ids(session):
    return {row.drive_file_id: row.id for row in session.query(ClassSet).all()}


def test_a_search_returns_the_chosen_sets_in_the_order_the_model_gave(session, session_factory):
    add_set(session, "f1", "Morning mountain", "Standing poses that root and steady.")
    add_set(session, "f2", "Evening unwind", "Forward folds and a long rest.")
    add_set(session, "f3", "Hip openers", "Low lunges.")
    ranking = json.dumps({"matches": [
        {"id": ids(session)["f2"], "reason": "a long rest for a restless mind"},
        {"id": ids(session)["f1"], "reason": "grounding"},
    ]})
    claude, api = make_claude(session_factory, [text_reply(ranking)])
    hits = search(session, claude, "I want my class to feel quieting, not sleepy", 2)
    assert [h.title for h in hits] == ["Evening unwind", "Morning mountain"]
    assert hits[0].reason == "a long rest for a restless mind"
    payload = json.loads(api.calls[0]["messages"][0]["content"][0]["text"])
    assert payload["n"] == 2 and len(payload["class_sets"]) == 3


def test_the_model_cannot_return_more_than_n(session, session_factory):
    add_set(session, "f1", "A", "a")
    add_set(session, "f2", "B", "b")
    add_set(session, "f3", "C", "c")
    reply = json.dumps({"matches": [{"id": i, "reason": "x"} for i in ids(session).values()]})
    claude, _ = make_claude(session_factory, [text_reply(reply)])
    assert len(search(session, claude, "steady", 2)) == 2


def test_an_id_that_was_not_offered_is_dropped(session, session_factory):
    add_set(session, "f1", "A", "a")
    reply = json.dumps({"matches": [{"id": 999, "reason": "made up"}, {"id": ids(session)["f1"], "reason": "real"}]})
    claude, _ = make_claude(session_factory, [text_reply(reply)])
    hits = search(session, claude, "anything", 5)
    assert [h.title for h in hits] == ["A"]


def test_no_matches_is_an_empty_answer_not_an_error(session, session_factory):
    add_set(session, "f1", "A", "a")
    claude, _ = make_claude(session_factory, [text_reply('{"matches": []}')])
    assert search(session, claude, "something else entirely", 5) == []


def test_an_empty_library_answers_without_calling_the_model(session, session_factory):
    claude, api = make_claude(session_factory, [])
    assert search(session, claude, "steady", 5) == []
    assert api.calls == []


@pytest.mark.parametrize("intention,n", [("", 5), ("   ", 5), ("steady", 0), ("steady", 51), ("x" * 501, 5)])
def test_bad_input_is_refused_before_any_call(session, session_factory, intention, n):
    add_set(session, "f1", "A", "a")
    claude, api = make_claude(session_factory, [])
    with pytest.raises(SearchError):
        search(session, claude, intention, n)
    assert api.calls == []


def test_an_unreadable_ranking_is_reported(session, session_factory):
    add_set(session, "f1", "A", "a")
    claude, _ = make_claude(session_factory, [text_reply("Here are some options...")])
    with pytest.raises(SearchError, match="could not be read"):
        search(session, claude, "steady", 3)


def test_a_set_is_summarized_from_its_text(session_factory):
    claude, api = make_claude(session_factory, [text_reply(json.dumps({
        "title": "Balance", "summary": "Tree and half moon.", "themes": ["balance"], "poses": ["tree"],
        "intentions": ["steady"]}))])
    summary = summarize_class_set(claude, "f1", "Tree pose, half moon.")
    assert summary.title == "Balance"
    assert "Tree pose" in api.calls[0]["messages"][0]["content"][0]["text"]


def test_a_summary_missing_its_title_is_rejected(session_factory):
    from pydantic import ValidationError

    claude, _ = make_claude(session_factory, [text_reply('{"summary": "x"}')])
    with pytest.raises(ValidationError):
        summarize_class_set(claude, "f1", "text")
