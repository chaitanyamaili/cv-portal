import io
import zipfile

from docx import Document
from pypdf import PdfReader

MIN_TEXT_CHARS = 50


class UnsupportedFileType(Exception):
    pass


class NoTextFound(Exception):
    pass


def _pdf_text(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _docx_text(data: bytes) -> str:
    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts.extend(cell.text for cell in row.cells)
    return "\n".join(parts)


def _is_docx(data: bytes) -> bool:
    if not data.startswith(b"PK\x03\x04"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return "word/document.xml" in z.namelist()
    except zipfile.BadZipFile:
        return False


def extract_text(data: bytes) -> str:
    """Extract text from PDF or DOCX bytes, detected by content, not filename."""
    if data.startswith(b"%PDF-"):
        try:
            text = _pdf_text(data)
        except Exception as exc:
            raise NoTextFound("PDF could not be parsed") from exc
    elif _is_docx(data):
        try:
            text = _docx_text(data)
        except Exception as exc:
            raise NoTextFound("DOCX could not be parsed") from exc
    else:
        raise UnsupportedFileType("Only PDF and DOCX are supported")
    text = text.strip()
    if len(text) < MIN_TEXT_CHARS:
        raise NoTextFound("No extractable text")
    return text
