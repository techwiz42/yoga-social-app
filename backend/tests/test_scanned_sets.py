import io
import json

import httpx
import pymupdf
import pytest
from PIL import Image
from sqlalchemy import select

from social_app.drive import DriveFile
from social_app.drive_sync import sync
from social_app.models import AuditEntry, ClassSet, InboxItem
from social_app.scan_pages import ScanError, render_pdf_pages
from social_app.together import TogetherClient, TogetherError
from tests.fakes import make_claude

PHOTOS = "photos"
CLASSES = "classes"
REPLY = json.dumps({"title": "Scanned flow", "summary": "A calm standing sequence.", "themes": ["balance"],
                    "poses": ["tree"], "intentions": ["steady"]})


def scanned_pdf(pages=1):
    """A PDF made only of page images, like the scans in the class-set folder: there is no text layer."""
    document = pymupdf.open()
    for _ in range(pages):
        image = Image.new("RGB", (1275, 1650), (250, 250, 245))
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG")
        page = document.new_page(width=612, height=792)
        page.insert_image(page.rect, stream=buffer.getvalue())
    data = document.tobytes()
    document.close()
    return data


def together_for(session_factory, handler, models=("moonshotai/Kimi-K3", "Qwen/Qwen3.5-9B")):
    return TogetherClient(httpx.Client(transport=httpx.MockTransport(handler)), "test-key", list(models),
                          session_factory, daily_token_limit=10**9, max_attempts=2, sleep=lambda _s: None)


def reply_body(text, model):
    return {"model": model, "choices": [{"message": {"content": text}}],
            "usage": {"prompt_tokens": 1200, "completion_tokens": 90}}


class FakeDrive:
    def __init__(self, files, contents):
        self.files = files
        self.contents = contents

    def list_files(self, folder_id):
        return list(self.files) if folder_id == CLASSES else []

    def download(self, file_id):
        return self.contents[file_id]

    def export_text(self, file_id):
        raise AssertionError("not used")


def test_a_scanned_pdf_is_rendered_and_read_through_togetherai(session, session_factory):
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=reply_body(REPLY, "moonshotai/Kimi-K3"))

    drive = FakeDrive([DriveFile("s1", "December flow.pdf", "application/pdf")], {"s1": scanned_pdf(pages=2)})
    together = together_for(session_factory, handler)
    report = sync(session, drive, make_claude(session_factory, [])[0], PHOTOS, CLASSES, together=together)
    assert report.class_sets_summarized == 1
    assert session.scalars(select(ClassSet)).one().title == "Scanned flow"
    parts = seen["body"]["messages"][1]["content"]
    images = [p for p in parts if p["type"] == "image_url"]
    assert len(images) == 2 and images[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    audit = session.scalars(select(AuditEntry).where(AuditEntry.action == "model_call")).one()
    assert audit.detail_json["provider"] == "together" and audit.detail_json["model"] == "moonshotai/Kimi-K3"


def test_when_the_default_model_fails_the_fallback_is_used(session_factory):
    calls = []

    def handler(request):
        model = json.loads(request.content)["model"]
        calls.append(model)
        if model == "moonshotai/Kimi-K3":
            return httpx.Response(503, json={"error": "busy"})
        return httpx.Response(200, json=reply_body(REPLY, model))

    text = together_for(session_factory, handler).complete(
        prompt="summarize_scanned_set", prompt_version="v1", system="s",
        content=[{"type": "text", "text": "x"}], max_tokens=10, refs={})
    assert text.model == "Qwen/Qwen3.5-9B"
    assert calls[0] == "moonshotai/Kimi-K3" and calls[-1] == "Qwen/Qwen3.5-9B"


def test_when_every_model_fails_the_set_waits_for_the_next_pass(session, session_factory):
    drive = FakeDrive([DriveFile("s1", "flow.pdf", "application/pdf")], {"s1": scanned_pdf()})
    together = together_for(session_factory, lambda request: httpx.Response(500, json={}))
    report = sync(session, drive, make_claude(session_factory, [])[0], PHOTOS, CLASSES, together=together)
    assert (report.class_sets_summarized, report.class_sets_pending) == (0, 1)
    assert session.query(ClassSet).count() == 0
    assert session.query(InboxItem).count() == 0


def test_a_scan_without_togetherai_configured_goes_to_the_inbox(session, session_factory):
    drive = FakeDrive([DriveFile("s1", "flow.pdf", "application/pdf")], {"s1": scanned_pdf()})
    sync(session, drive, make_claude(session_factory, [])[0], PHOTOS, CLASSES, together=None)
    item = session.scalars(select(InboxItem)).one()
    assert item.kind == "unreadable_class_set"


def test_a_pdf_with_too_many_pages_is_flagged_with_the_reason(session, session_factory):
    drive = FakeDrive([DriveFile("s1", "long.pdf", "application/pdf")], {"s1": scanned_pdf(pages=31)})
    together = together_for(session_factory, lambda request: httpx.Response(200, json=reply_body(REPLY, "x")))
    sync(session, drive, make_claude(session_factory, [])[0], PHOTOS, CLASSES, together=together)
    assert "limit is 30" in session.scalars(select(InboxItem.detail)).one()


def test_a_file_that_is_not_a_pdf_cannot_be_rendered():
    with pytest.raises(ScanError, match="could not be opened"):
        render_pdf_pages(b"not a pdf at all")


def test_a_togetherai_client_needs_a_key_and_a_model(session_factory):
    with pytest.raises(ValueError):
        TogetherClient(httpx.Client(), "", ["m"], session_factory, daily_token_limit=1)


def test_a_reply_without_text_is_a_failed_call_not_a_crash(session_factory):
    def handler(request):
        return httpx.Response(200, json={"model": "m", "choices": [{"message": {"reasoning": "thinking"}}],
                                         "usage": {"prompt_tokens": 1, "completion_tokens": 1}})

    with pytest.raises(TogetherError, match="no text"):
        together_for(session_factory, handler, models=("only",)).complete(
            prompt="p", prompt_version="v1", system="s", content=[{"type": "text", "text": "x"}],
            max_tokens=5, refs={})


def test_an_unreadable_summary_is_flagged_and_the_pass_continues(session, session_factory):
    def handler(request):
        return httpx.Response(200, json=reply_body("I could not tell what this is.", "moonshotai/Kimi-K3"))

    drive = FakeDrive([DriveFile("s1", "one.pdf", "application/pdf"), DriveFile("s2", "two.pdf", "application/pdf")],
                      {"s1": scanned_pdf(), "s2": scanned_pdf()})
    together = together_for(session_factory, handler)
    report = sync(session, drive, make_claude(session_factory, [])[0], PHOTOS, CLASSES, together=together)
    assert report.class_sets_summarized == 0
    assert session.query(InboxItem).filter(InboxItem.kind == "unreadable_class_set").count() == 2


def test_a_scanned_summary_with_no_json_is_asked_again_before_it_is_flagged(session, session_factory):
    from social_app.class_sets import summarize_scanned_set

    replies = iter(["I could not read this page clearly.", reply_body(REPLY, "x")])
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json=next(replies))

    together = together_for(session_factory, handler)
    summary = summarize_scanned_set(together, "s1", [(b"x", "image/jpeg")])
    assert len(calls) == 2 and summary.title


def test_a_long_scan_is_rendered_page_by_page_at_a_lower_resolution():
    from social_app.scan_pages import render_pdf_pages

    short = render_pdf_pages(scanned_pdf(pages=2))
    long = render_pdf_pages(scanned_pdf(pages=13))
    assert len(long) == 13
    short_size = Image.open(io.BytesIO(short[0][0])).size
    long_size = Image.open(io.BytesIO(long[0][0])).size
    assert long_size[0] < short_size[0] and long_size[1] < short_size[1]
