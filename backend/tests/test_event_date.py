"""An event date is optional. A date alone is enough; a missing time is midnight, which is not a real event time."""
from datetime import datetime

from social_app.api import _event_time
from social_app.class_posts import _has_time


def test_no_date_means_the_post_is_not_for_an_event():
    assert _event_time("", "") is None
    assert _event_time("", "10:30") is None


def test_a_date_alone_is_an_event_with_no_time():
    when = _event_time("2027-01-05", "")
    assert when == datetime(2027, 1, 5, 0, 0)
    assert not _has_time(when)


def test_a_date_and_time_is_an_event_with_a_time():
    when = _event_time("2027-01-05", "10:30")
    assert when == datetime(2027, 1, 5, 10, 30)
    assert _has_time(when)
