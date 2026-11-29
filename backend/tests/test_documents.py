import io

import pytest
from docx import Document
from reportlab.pdfgen import canvas

from social_app.documents import extract_text, kind_for


def test_txt_is_read_as_utf8():
    assert extract_text("txt", "2026-12-02 6pm | Theme: Balance".encode()) == "2026-12-02 6pm | Theme: Balance"


def test_docx_paragraphs_are_read():
    document = Document()
    document.add_paragraph("2026-12-02 6pm | Theme: Balance")
    document.add_paragraph("2026-12-04 9am | Poses: cat, cow")
    buffer = io.BytesIO()
    document.save(buffer)
    text = extract_text("docx", buffer.getvalue())
    assert "2026-12-02 6pm | Theme: Balance" in text
    assert "2026-12-04 9am | Poses: cat, cow" in text


def test_pdf_text_is_read():
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer)
    pdf.drawString(72, 720, "2026-12-02 6pm | Theme: Balance")
    pdf.save()
    assert "2026-12-02 6pm | Theme: Balance" in extract_text("pdf", buffer.getvalue())


@pytest.mark.parametrize("name,kind", [("Schedule.PDF", "pdf"), ("class-set.docx", "docx"), ("notes.txt", "txt")])
def test_supported_extensions_map_to_their_kind(name, kind):
    assert kind_for(name) == kind


@pytest.mark.parametrize("name", ["photo.jpg", "schedule.xlsx", "noextension"])
def test_other_files_are_refused(name):
    with pytest.raises(ValueError):
        kind_for(name)
