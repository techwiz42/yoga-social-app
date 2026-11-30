import json
from dataclasses import dataclass

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import prompts
from .claude import Claude
from .models import ClassSet

MAX_SEARCH_RESULTS = 50
MAX_INTENTION_CHARS = 500
MAX_DOCUMENT_CHARS = 40000


class SetSummary(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    summary: str = Field(min_length=1, max_length=1200)
    themes: list[str] = Field(default_factory=list, max_length=20)
    poses: list[str] = Field(default_factory=list, max_length=80)
    intentions: list[str] = Field(default_factory=list, max_length=20)


@dataclass(frozen=True)
class SearchHit:
    class_set_id: int
    drive_file_id: str
    title: str
    reason: str


class SearchError(Exception):
    pass


def _json_object(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("the model reply contained no JSON object")
    return json.loads(text[start:end + 1])


def summarize_class_set(claude: Claude, drive_file_id: str, document_text: str) -> SetSummary:
    version, system = prompts.load("summarize_class_set")
    reply = claude.complete(
        prompt="summarize_class_set", prompt_version=version, system=system,
        content=[{"type": "text", "text": document_text[:MAX_DOCUMENT_CHARS]}],
        max_tokens=1000, refs={"drive_file_id": drive_file_id},
    )
    return SetSummary.model_validate(_json_object(reply.text))


def summarize_scanned_set(together, drive_file_id: str, pages: list[tuple[bytes, str]]) -> SetSummary:
    from .together import image_part

    version, system = prompts.load("summarize_scanned_set")
    content = [{"type": "text", "text": f"The class set has {len(pages)} page(s), in order."}]
    content += [image_part(data, mime) for data, mime in pages]
    refs = {"drive_file_id": drive_file_id, "pages": len(pages)}
    for attempt in range(2):
        reply = together.complete(
            prompt="summarize_scanned_set", prompt_version=version, system=system, content=content,
            max_tokens=4000, refs={**refs, "attempt": attempt + 1},
        )
        try:
            return SetSummary.model_validate(_json_object(reply.text))
        except ValueError:
            if attempt == 1:
                raise
    raise ValueError("the scanned summary could not be read")


def upsert_class_set(session: Session, drive_file_id: str, content_hash: str, summary: SetSummary) -> ClassSet:
    row = session.scalar(select(ClassSet).where(ClassSet.drive_file_id == drive_file_id))
    if row is None:
        row = ClassSet(drive_file_id=drive_file_id)
        session.add(row)
    row.content_hash = content_hash
    row.title = summary.title
    row.summary = summary.summary
    row.themes = list(summary.themes)
    row.poses = list(summary.poses)
    row.intentions = list(summary.intentions)
    session.commit()
    return row


def search(session: Session, claude: Claude, intention: str, n: int) -> list[SearchHit]:
    """Rank the class sets by how well they serve an intention, by meaning. The model may choose only among the
    class sets it was given, and no more than n of them."""
    intention = intention.strip()
    if not intention:
        raise SearchError("type an intention to search for")
    if len(intention) > MAX_INTENTION_CHARS:
        raise SearchError(f"keep the intention under {MAX_INTENTION_CHARS} characters")
    if not 1 <= n <= MAX_SEARCH_RESULTS:
        raise SearchError(f"n must be between 1 and {MAX_SEARCH_RESULTS}")

    sets = session.scalars(select(ClassSet).order_by(ClassSet.id)).all()
    if not sets:
        return []
    by_id = {row.id: row for row in sets}
    candidates = [
        {"id": row.id, "title": row.title, "summary": row.summary, "themes": row.themes,
         "intentions": row.intentions}
        for row in sets
    ]
    version, system = prompts.load("rank_class_sets")
    payload = json.dumps({"intention": intention, "n": n, "class_sets": candidates}, ensure_ascii=False)
    reply = claude.complete(
        prompt="rank_class_sets", prompt_version=version, system=system,
        content=[{"type": "text", "text": payload}], max_tokens=1500,
        refs={"intention_chars": len(intention), "n": n, "candidates": len(sets)},
    )
    try:
        data = _json_object(reply.text)
        raw_matches = data["matches"]
    except (ValueError, KeyError, TypeError) as exc:
        raise SearchError(f"the search reply could not be read: {exc}") from exc

    hits: list[SearchHit] = []
    seen: set[int] = set()
    for match in raw_matches:
        try:
            class_set_id = int(match["id"])
            reason = str(match.get("reason", "")).strip()
        except (KeyError, TypeError, ValueError):
            continue
        if class_set_id not in by_id or class_set_id in seen:
            continue
        seen.add(class_set_id)
        row = by_id[class_set_id]
        hits.append(SearchHit(class_set_id=row.id, drive_file_id=row.drive_file_id, title=row.title, reason=reason))
        if len(hits) == n:
            break
    return hits
