import io

from PIL import Image

RENDER_DPI = 150
MAX_EDGE_PX = 1600
MAX_PAGES = 12


class ScanError(Exception):
    pass


def render_pdf_pages(data: bytes, max_pages: int = MAX_PAGES) -> list[tuple[bytes, str]]:
    """Each page of a PDF as a JPEG for a vision model, at a fixed resolution with the long edge capped."""
    import pymupdf

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ScanError(f"the PDF could not be opened: {exc}") from exc
    try:
        if doc.page_count < 1:
            raise ScanError("the PDF has no pages")
        if doc.page_count > max_pages:
            raise ScanError(f"the PDF has {doc.page_count} pages; the limit is {max_pages}")
        zoom = pymupdf.Matrix(RENDER_DPI / 72, RENDER_DPI / 72)
        pages: list[tuple[bytes, str]] = []
        for index in range(doc.page_count):
            pixmap = doc[index].get_pixmap(matrix=zoom, alpha=False)
            image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
            if max(image.size) > MAX_EDGE_PX:
                image.thumbnail((MAX_EDGE_PX, MAX_EDGE_PX), Image.LANCZOS)
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=85)
            pages.append((buffer.getvalue(), "image/jpeg"))
        return pages
    finally:
        doc.close()
