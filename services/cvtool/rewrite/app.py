import base64

from fastapi import File, Form, UploadFile
from starlette.concurrency import run_in_threadpool

from cvtool.common.app import call_llm, create_app
from cvtool.common.docx_out import StructuredCV, cv_to_docx
from cvtool.common.inputs import read_cv_input
from cvtool.common.llm import LLMError
from cvtool.prompts import REWRITE_SCHEMA, REWRITE_SYSTEM, build_user_message

app = create_app("rewrite")


@app.post("/")
async def rewrite(cv: UploadFile = File(...), job_description: str = Form(...)):
    inp = await read_cv_input(cv, job_description)
    result = await run_in_threadpool(
        call_llm,
        name="rewrite_cv",
        schema=REWRITE_SCHEMA,
        system=REWRITE_SYSTEM,
        user=build_user_message(inp.cv_text, inp.job_description),
        max_tokens=16000,
    )
    try:
        structured = StructuredCV.from_dict(result)
        docx_bytes = cv_to_docx(structured)
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise LLMError("Claude CV structure was invalid") from e
    return {
        "changes": result["changes"],
        "docx_base64": base64.b64encode(docx_bytes).decode(),
        "filename": "cv-ats.docx",
    }
