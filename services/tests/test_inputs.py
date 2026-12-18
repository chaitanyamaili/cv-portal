import io

import pytest
from fastapi import HTTPException, UploadFile

from cvtool.common.inputs import (
    MAX_CV_CHARS,
    MAX_DOCX_XML_BYTES,
    MAX_JD_CHARS,
    TONES,
    CVInput,
    read_cv_input,
    validate_tone,
)


def _upload(data: bytes) -> UploadFile:
    return UploadFile(file=io.BytesIO(data), filename="x")


async def test_text_file_is_415():
    with pytest.raises(HTTPException) as e:
        await read_cv_input(_upload(b"hello " * 50), "A job")
    assert e.value.status_code == 415
    assert e.value.detail == "Unsupported file type. Upload a PDF or DOCX."


async def test_blank_pdf_is_422(blank_pdf_bytes):
    with pytest.raises(HTTPException) as e:
        await read_cv_input(_upload(blank_pdf_bytes), "A job")
    assert e.value.status_code == 422
    assert e.value.detail == (
        "Could not read text from this CV; upload a text-based PDF or DOCX."
    )


async def test_empty_job_description_is_422(docx_cv_bytes):
    with pytest.raises(HTTPException) as e:
        await read_cv_input(_upload(docx_cv_bytes), "   ")
    assert e.value.status_code == 422
    assert e.value.detail == "Job description is empty."


async def test_valid_input(docx_cv_bytes):
    result = await read_cv_input(_upload(docx_cv_bytes), "  Python role \n")
    assert isinstance(result, CVInput)
    assert result.job_description == "Python role"
    assert "Senior Python Engineer" in result.cv_text


def _docx_with_document_xml(xml_size: int | None) -> bytes:
    """Zip that looks like a DOCX; xml_size None omits word/document.xml."""
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        if xml_size is not None:
            z.writestr("word/document.xml", b"<a>" + b" " * xml_size + b"</a>")
    return buf.getvalue()


def _docx_with_text(text: str) -> bytes:
    from docx import Document

    d = Document()
    d.add_paragraph(text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


async def test_cv_text_over_limit_is_422():
    data = _docx_with_text("word " * 12_001)  # 60,005 chars
    with pytest.raises(HTTPException) as e:
        await read_cv_input(_upload(data), "A job")
    assert e.value.status_code == 422
    assert e.value.detail == "CV is too long (max 60,000 characters of text)."


async def test_cv_text_at_limit_is_ok():
    result = await read_cv_input(_upload(_docx_with_text("a" * MAX_CV_CHARS)), "A job")
    assert len(result.cv_text) == MAX_CV_CHARS


async def test_job_description_over_limit_is_422(docx_cv_bytes):
    with pytest.raises(HTTPException) as e:
        await read_cv_input(_upload(docx_cv_bytes), "j" * (MAX_JD_CHARS + 1))
    assert e.value.status_code == 422
    assert e.value.detail == "Job description is too long (max 20,000 characters)."


async def test_job_description_at_limit_is_ok(docx_cv_bytes):
    result = await read_cv_input(_upload(docx_cv_bytes), "j" * MAX_JD_CHARS)
    assert len(result.job_description) == MAX_JD_CHARS


async def test_docx_xml_over_limit_is_422():
    data = _docx_with_document_xml(MAX_DOCX_XML_BYTES + 1)
    with pytest.raises(HTTPException) as e:
        await read_cv_input(_upload(data), "A job")
    assert e.value.status_code == 422
    assert e.value.detail == "Could not read this DOCX."


async def test_docx_missing_document_xml_is_422():
    with pytest.raises(HTTPException) as e:
        await read_cv_input(_upload(_docx_with_document_xml(None)), "A job")
    assert e.value.status_code == 422
    assert e.value.detail == "Could not read this DOCX."


async def test_docx_size_checked_before_parsing(monkeypatch):
    def boom(data):
        raise AssertionError("must not parse an oversize DOCX")

    monkeypatch.setattr("cvtool.common.inputs.extract_text", boom)
    with pytest.raises(HTTPException) as e:
        await read_cv_input(_upload(_docx_with_document_xml(MAX_DOCX_XML_BYTES + 1)), "A job")
    assert e.value.status_code == 422


def test_validate_tone():
    for t in TONES:
        assert validate_tone(t) == t
    with pytest.raises(HTTPException) as e:
        validate_tone("friendly")
    assert e.value.status_code == 422
    assert "professional, warm, enthusiastic, concise" in e.value.detail
