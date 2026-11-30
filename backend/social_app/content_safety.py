import re

HEALTH_TERMS = ("cure", "heal", "treat", "therapy", "diagnose", "injur", "weight loss", "lose weight", "guarantee")
GRAVE_TERMS = ("grave", "mausoleum", "tomb", "headstone", "tombstone")

# "treats" (as in "stay for the treats") is a studio phrase, not the health word "treat".
_NOT_A_HEALTH_WORD = {"treat": r"treat(?!s\b)"}
_TERM_PATTERNS = [_NOT_A_HEALTH_WORD.get(t, re.escape(t)) for t in HEALTH_TERMS + GRAVE_TERMS]
_PATTERN = re.compile(r"\b(?:" + "|".join(_TERM_PATTERNS) + r")", re.IGNORECASE)
_TIME_12 = re.compile(r"\b(\d{1,2})(?::([0-5]\d))?\s*(am|pm)\b", re.IGNORECASE)
_TIME_24 = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b(?!\s*(?:am|pm))", re.IGNORECASE)


def flag_reason(text: str) -> str | None:
    """Return why text must be held for a human, or None when no rule applies. Rules are in addition to
    the prompt, never a replacement for it."""
    match = _PATTERN.search(text)
    if match is None:
        return None
    term = match.group(0).lower()
    kind = "grave-site reference" if any(term.startswith(g) for g in GRAVE_TERMS) else "health or outcome language"
    return f"{kind}: '{term}'"


def times_in(text: str) -> set[str]:
    """Every clock time in the text, normalised to 24-hour HH:MM."""
    found: set[str] = set()
    for hour, minute, meridiem in _TIME_12.findall(text):
        hour_value = int(hour)
        if not 1 <= hour_value <= 12:
            continue
        hour_value = hour_value % 12 + (12 if meridiem.lower() == "pm" else 0)
        found.add(f"{hour_value:02d}:{minute or '00'}")
    for hour, minute in _TIME_24.findall(text):
        found.add(f"{int(hour):02d}:{minute}")
    return found


def unsupported_times(text: str, allowed: set[str]) -> list[str]:
    """Times the text states that the class record does not contain. Such a caption must not be published."""
    return sorted(times_in(text) - allowed)


def release_problem(people_present: bool, has_release: bool) -> str | None:
    """Group and studio photos are used by default. `has_release` is False only when someone in the photo has asked
    not to appear, which blocks it until the studio allows it again."""
    if people_present and not has_release:
        return "someone in this photo asked not to appear"
    return None
