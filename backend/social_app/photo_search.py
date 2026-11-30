import json
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import prompts
from .claude import Claude
from .class_sets import MAX_INTENTION_CHARS, MAX_SEARCH_RESULTS, SearchError, _json_object
from .content_safety import release_problem
from .models import Media


@dataclass(frozen=True)
class PhotoHit:
    media_id: int
    notes: str
    reason: str


def search_photos(session: Session, claude: Claude, intention: str, n: int) -> list[PhotoHit]:
    """Rank the photos that may be published by how well they suit an intention, by meaning. Photos that are not
    reviewed, or that show people without a release, are never offered to the model."""
    intention = intention.strip()
    if not intention:
        raise SearchError("type an intention to search for")
    if len(intention) > MAX_INTENTION_CHARS:
        raise SearchError(f"keep the intention under {MAX_INTENTION_CHARS} characters")
    if not 1 <= n <= MAX_SEARCH_RESULTS:
        raise SearchError(f"n must be between 1 and {MAX_SEARCH_RESULTS}")

    eligible = [m for m in session.scalars(select(Media).where(Media.hidden.is_(False)).order_by(Media.id)).all()
                if m.score is not None and release_problem(m.people_present, m.has_release) is None]
    if not eligible:
        return []
    by_id = {m.id: m for m in eligible}
    version, system = prompts.load("rank_photos")
    payload = json.dumps({"intention": intention, "n": n,
                          "photos": [{"id": m.id, "notes": m.notes or "", "score": m.score} for m in eligible]},
                         ensure_ascii=False)
    reply = claude.complete(prompt="rank_photos", prompt_version=version, system=system,
                            content=[{"type": "text", "text": payload}], max_tokens=1000,
                            refs={"intention_chars": len(intention), "n": n, "candidates": len(eligible)})
    try:
        raw_matches = _json_object(reply.text)["matches"]
    except (ValueError, KeyError, TypeError) as exc:
        raise SearchError(f"the photo search reply could not be read: {exc}") from exc

    hits: list[PhotoHit] = []
    seen: set[int] = set()
    for match in raw_matches:
        try:
            media_id = int(match["id"])
            reason = str(match.get("reason", "")).strip()
        except (KeyError, TypeError, ValueError):
            continue
        if media_id not in by_id or media_id in seen:
            continue
        seen.add(media_id)
        hits.append(PhotoHit(media_id=media_id, notes=by_id[media_id].notes or "", reason=reason))
        if len(hits) == n:
            break
    return hits
