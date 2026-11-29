from social_app.schedule_parser import parse_schedule


def only_class(text):
    result = parse_schedule(text)
    assert len(result.classes) == 1, result
    return result.classes[0]


def test_iso_date_with_12_hour_time_theme_and_poses():
    c = only_class("2026-12-02 6:30 pm | Theme: Balance | Poses: tree, warrior II, child's pose")
    assert (c.date, c.time, c.theme) == ("2026-12-02", "18:30", "Balance")
    assert c.poses == ["tree", "warrior II", "child's pose"]


def test_us_and_written_dates_are_read():
    assert only_class("12/2/2026 9am").date == "2026-12-02"
    assert only_class("Dec 2, 2026 9:00 AM").date == "2026-12-02"


def test_24_hour_time_is_read():
    assert only_class("2026-12-02 18:00").time == "18:00"


def test_missing_theme_and_poses_stay_empty_rather_than_invented():
    c = only_class("2026-12-02 6pm")
    assert c.theme is None
    assert c.poses == []


def test_missing_time_stays_empty_rather_than_invented():
    c = only_class("2026-12-02 | Theme: Balance")
    assert c.time is None
    assert c.theme == "Balance"


def test_lines_without_a_date_are_ignored_as_news_and_headings():
    result = parse_schedule("December schedule\nStudio closed for maintenance on the 15th of the month\n")
    assert result.classes == []
    assert result.issues == []


def test_an_impossible_date_is_an_issue_not_a_class():
    result = parse_schedule("2026-13-45 6pm | Theme: Balance")
    assert result.classes == []
    assert result.issues[0].reason == "date could not be read"


def test_a_garbled_time_is_an_issue_not_a_guess():
    result = parse_schedule("2026-12-02 25:99 | Theme: Balance")
    assert result.classes == []
    assert result.issues[0].reason == "time could not be read"


def test_line_numbers_are_kept_for_review():
    text = "heading\n\n2026-12-02 6pm\n2026-02-30 6pm\n"
    result = parse_schedule(text)
    assert [c.line_no for c in result.classes] == [3]
    assert [i.line_no for i in result.issues] == [4]
