import base64

from fastapi import File, Form, UploadFile
from starlette.concurrency import run_in_threadpool

from cvtool.common.app import call_llm, create_app
from cvtool.common.docx_out import letter_to_docx
from cvtool.common.inputs import read_cv_input, validate_tone
from cvtool.common.llm import LLMError
from cvtool.prompts import COVER_SCHEMA, COVER_SYSTEM, build_user_message

app = create_app("cover")


@app.post("/")
async def cover(
    cv: UploadFile = File(...),
    job_description: str = Form(...),
    tone: str = Form("professional"),
):
    validate_tone(tone)
    inp = await read_cv_input(cv, job_description)
    result = await run_in_threadpool(
        call_llm,
        name="write_cover_letter",
        schema=COVER_SCHEMA,
        system=COVER_SYSTEM,
        user=build_user_message(inp.cv_text, inp.job_description, extra=f"Tone: {tone}"),
        max_tokens=8000,
    )
    letter = result["letter"]
    if not isinstance(letter, str):
        raise LLMError("Claude letter was not text")
    return {
        "letter": letter,
        "docx_base64": base64.b64encode(letter_to_docx(letter)).decode(),
        "filename": "cover-letter.docx",
    }
