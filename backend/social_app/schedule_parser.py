import re
from dataclasses import dataclass, field
from datetime import date

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}

ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
US_DATE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
WORD_DATE = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})\b", re.I)
DATE_LIKE = re.compile(r"\b\d{4}-\d{1,2}-\d{1,2}\b|\b\d{1,2}/\d{1,2}/\d{2,4}\b|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}\b", re.I)
TIME_12 = re.compile(r"\b(\d{1,2})(?::([0-5]\d))?\s*(am|pm)\b", re.I)
TIME_24 = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
TIME_LIKE = re.compile(r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b|\b\d{1,2}:\d{2}\b", re.I)
THEME = re.compile(r"\bTheme:\s*([^|]+?)\s*(?:\||$)", re.I)
POSES = re.compile(r"\bPoses:\s*(.+?)\s*(?:\||$)", re.I)


@dataclass
class ParsedClass:
    date: str
    time: str | None
    theme: str | None
    poses: list[str]
    line_no: int


@dataclass
class Issue:
    line_no: int
    line: str
    reason: str


@dataclass
class ParseResult:
    classes: list[ParsedClass] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)


def _iso(year: int, month: int, day: int) -> str | None:
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _parse_date(line: str) -> str | None:
    if m := ISO_DATE.search(line):
        return _iso(int(m[1]), int(m[2]), int(m[3]))
    if m := US_DATE.search(line):
        return _iso(int(m[3]), int(m[1]), int(m[2]))
    if m := WORD_DATE.search(line):
        return _iso(int(m[3]), MONTHS[m[1].lower()[:3]], int(m[2]))
    return None


def _parse_time(line: str) -> str | None:
    if m := TIME_12.search(line):
        hour, minute, meridiem = int(m[1]), int(m[2] or 0), m[3].lower()
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if meridiem == "pm" else 0)
        return f"{hour:02d}:{minute:02d}"
    if m := TIME_24.search(line):
        return f"{int(m[1]):02d}:{m[2]}"
    return None


def _split_poses(raw: str) -> list[str]:
    return [p.strip() for p in raw.split(",") if p.strip()]


def parse_schedule(text: str) -> ParseResult:
    """One class per line. A line counts as a class when it has a date. A line with a date-like token
    that cannot be read (for example 2026-13-45), or a time-like token that cannot be read, is an issue
    rather than a guess. Lines without a date are ignored (studio news, headings)."""
    result = ParseResult()
    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        has_date_token = bool(DATE_LIKE.search(line))
        iso = _parse_date(line)
        if not has_date_token:
            continue
        if iso is None:
            result.issues.append(Issue(line_no, line, "date could not be read"))
            continue
        time_token = TIME_LIKE.search(line)
        time = _parse_time(line)
        if time_token and time is None:
            result.issues.append(Issue(line_no, line, "time could not be read"))
            continue
        theme_match = THEME.search(line)
        poses_match = POSES.search(line)
        result.classes.append(ParsedClass(
            date=iso,
            time=time,
            theme=theme_match[1].strip() if theme_match else None,
            poses=_split_poses(poses_match[1]) if poses_match else [],
            line_no=line_no,
        ))
    return result
