import pytest

from social_app.content_safety import flag_reason


@pytest.mark.parametrize("text", [
    "This class will cure your stress.",
    "Yoga can heal your back.",
    "Gentle therapy for the neck.",
    "We diagnose posture problems.",
    "Safe weight loss through yoga.",
    "Guaranteed results in six weeks.",
    "Helps with injury recovery.",
    "A treatment for tight hips.",
])
def test_health_and_outcome_language_is_flagged(text):
    assert flag_reason(text) is not None


@pytest.mark.parametrize("text", ["Grave-side sunrise practice", "Visit the mausoleum garden", "headstone row"])
def test_grave_references_are_flagged(text):
    reason = flag_reason(text)
    assert reason is not None and "grave-site" in reason


def test_matching_ignores_case():
    assert flag_reason("CURE for everything") is not None


def test_ordinary_studio_copy_is_allowed():
    assert flag_reason("Join us on the lawn for a calm sunset flow. All levels welcome.") is None


def test_the_reason_names_the_matched_word():
    assert flag_reason("this will heal you") == "health or outcome language: 'heal'"


def test_the_studio_phrase_stay_for_the_treats_is_not_a_health_claim():
    assert flag_reason("Come for the YOGA, stay for the treats.") is None
    assert flag_reason("A treatment for tight hips.") is not None
