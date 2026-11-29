import io

SUPPORTED_KINDS = ("pdf", "docx", "txt")


def kind_for(filename: str) -> str:
    lowered = filename.lower()
    for kind in SUPPORTED_KINDS:
        if lowered.endswith(f".{kind}"):
            return kind
    raise ValueError(f"unsupported file type for {filename!r}; accepted: {', '.join(SUPPORTED_KINDS)}")


def extract_text(kind: str, data: bytes) -> str:
    if kind == "txt":
        return data.decode("utf-8")
    if kind == "pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    if kind == "docx":
        from docx import Document

        document = Document(io.BytesIO(data))
        return "\n".join(paragraph.text for paragraph in document.paragraphs)
    raise ValueError(f"unsupported kind {kind!r}")
