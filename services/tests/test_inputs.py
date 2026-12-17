import io

import pytest
from fastapi import HTTPException, UploadFile

from cvtool.common.inputs import CVInput, read_cv_input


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
