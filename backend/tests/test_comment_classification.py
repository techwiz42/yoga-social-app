import pytest

from social_app.comments import classify


@pytest.mark.parametrize("text,topic", [
    ("What time is the next class?", "class_times"),
    ("How much is a drop-in?", "prices"),
    ("Can I book for Saturday?", "booking"),
    ("Where do I park?", "directions"),
])
def test_routine_questions_get_their_topic(text, topic):
    verdict = classify(text)
    assert (verdict.category, verdict.topic) == ("routine", topic)


@pytest.mark.parametrize("text", ["Thank you, this was lovely!", "Amazing class, I love it"])
def test_praise_gets_a_thank_you(text):
    verdict = classify(text)
    assert (verdict.category, verdict.topic) == ("praise", "thanks")


@pytest.mark.parametrize("text", [
    "I want a refund",
    "My back hurt after class",
    "Is this safe for my pregnancy?",
    "This class will cure my anxiety",
    "Are you people haunted by the cemetery?",
    "I'm angry about the parking",
])
def test_complaints_health_and_venue_talk_go_to_the_owner(text):
    assert classify(text).category == "needs_human"


def test_a_question_that_is_not_routine_goes_to_the_owner():
    assert classify("Do you do private sessions for groups?").category == "needs_human"


def test_a_routine_question_with_a_complaint_goes_to_the_owner():
    assert classify("What time is class? The last one was terrible").category == "needs_human"


def test_two_routine_topics_in_one_comment_go_to_the_owner():
    assert classify("What time is it and how much does it cost?").category == "needs_human"


def test_a_place_mention_without_a_question_is_not_answered_as_a_routine_question():
    verdict = classify("Thanks for the class where I found my calm")
    assert verdict.category == "praise"


def test_a_long_comment_goes_to_the_owner():
    assert classify("What time? " + "x" * 400).category == "needs_human"


def test_the_reason_is_recorded_for_the_owner():
    assert classify("I want a refund").reason is not None
