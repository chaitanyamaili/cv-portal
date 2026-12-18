import io
import zipfile
from dataclasses import dataclass

from fastapi import HTTPException, UploadFile

from cvtool.common.extract import NoTextFound, UnsupportedFileType, extract_text


MAX_CV_CHARS = 60_000
MAX_JD_CHARS = 20_000
MAX_DOCX_XML_BYTES = 20 * 1024 * 1024  # uncompressed word/document.xml: zip-bomb guard
TONES = ("professional", "warm", "enthusiastic", "concise")


def validate_tone(tone: str) -> str:
    if tone not in TONES:
        raise HTTPException(422, f"Tone must be one of: {', '.join(TONES)}.")
    return tone


def _check_docx_size(data: bytes) -> None:
    """Reject DOCX files whose main XML would inflate past the limit, before parsing."""
    if not data.startswith(b"PK\x03\x04"):
        return
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            size = z.getinfo("word/document.xml").file_size
    except (zipfile.BadZipFile, KeyError):
        raise HTTPException(422, "Could not read this DOCX.")
    if size > MAX_DOCX_XML_BYTES:
        raise HTTPException(422, "Could not read this DOCX.")


@dataclass(frozen=True)
class CVInput:
    cv_text: str
    job_description: str


async def read_cv_input(cv: UploadFile, job_description: str) -> CVInput:
    data = await cv.read()
    _check_docx_size(data)
    try:
        cv_text = extract_text(data)
    except UnsupportedFileType:
        raise HTTPException(415, "Unsupported file type. Upload a PDF or DOCX.")
    except NoTextFound:
        raise HTTPException(
            422,
            "Could not read text from this CV; upload a text-based PDF or DOCX.",
        )
    if len(cv_text) > MAX_CV_CHARS:
        raise HTTPException(422, "CV is too long (max 60,000 characters of text).")
    jd = job_description.strip()
    if not jd:
        raise HTTPException(422, "Job description is empty.")
    if len(jd) > MAX_JD_CHARS:
        raise HTTPException(422, "Job description is too long (max 20,000 characters).")
    return CVInput(cv_text=cv_text, job_description=jd)
