import re

HEALTH_TERMS = ("cure", "heal", "treat", "therapy", "diagnose", "injur", "weight loss", "lose weight", "guarantee")
GRAVE_TERMS = ("grave", "mausoleum", "tomb", "headstone", "tombstone")

_PATTERN = re.compile(r"\b(?:" + "|".join(re.escape(t) for t in HEALTH_TERMS + GRAVE_TERMS) + r")", re.IGNORECASE)


def flag_reason(text: str) -> str | None:
    """Return why text must be held for a human, or None when no rule applies. Rules are in addition to
    the prompt, never a replacement for it."""
    match = _PATTERN.search(text)
    if match is None:
        return None
    term = match.group(0).lower()
    kind = "grave-site reference" if any(term.startswith(g) for g in GRAVE_TERMS) else "health or outcome language"
    return f"{kind}: '{term}'"
