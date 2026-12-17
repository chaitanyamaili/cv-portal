import io
import zipfile

import pytest

from cvtool.common.extract import NoTextFound, UnsupportedFileType, extract_text


def test_docx_text_extracted(docx_cv_bytes):
    text = extract_text(docx_cv_bytes)
    assert "Senior Python Engineer" in text
    assert "FastAPI" in text  # table cell text


def test_pdf_text_extracted(text_pdf_bytes):
    assert "Senior Python Engineer" in extract_text(text_pdf_bytes)


def test_blank_pdf_raises_no_text(blank_pdf_bytes):
    with pytest.raises(NoTextFound):
        extract_text(blank_pdf_bytes)


def test_plain_text_rejected():
    with pytest.raises(UnsupportedFileType):
        extract_text(b"hello " * 50)


def test_png_named_pdf_rejected():
    with pytest.raises(UnsupportedFileType):
        extract_text(b"\x89PNG\r\n\x1a\n" + b"0" * 100)


def test_random_zip_rejected():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("hello.txt", "hi")
    with pytest.raises(UnsupportedFileType):
        extract_text(buf.getvalue())
