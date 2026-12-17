from dataclasses import dataclass

from fastapi import HTTPException, UploadFile

from cvtool.common.extract import NoTextFound, UnsupportedFileType, extract_text


@dataclass(frozen=True)
class CVInput:
    cv_text: str
    job_description: str


async def read_cv_input(cv: UploadFile, job_description: str) -> CVInput:
    data = await cv.read()
    try:
        cv_text = extract_text(data)
    except UnsupportedFileType:
        raise HTTPException(415, "Unsupported file type. Upload a PDF or DOCX.")
    except NoTextFound:
        raise HTTPException(
            422,
            "Could not read text from this CV; upload a text-based PDF or DOCX.",
        )
    jd = job_description.strip()
    if not jd:
        raise HTTPException(422, "Job description is empty.")
    return CVInput(cv_text=cv_text, job_description=jd)
