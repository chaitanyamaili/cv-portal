from fastapi import File, Form, UploadFile
from starlette.concurrency import run_in_threadpool

from cvtool.common.app import call_llm, create_app
from cvtool.common.inputs import read_cv_input
from cvtool.common.llm import LLMError
from cvtool.prompts import SCORE_SCHEMA, SCORE_SYSTEM, build_user_message

app = create_app("score")


@app.post("/")
async def score(cv: UploadFile = File(...), job_description: str = Form(...)):
    inp = await read_cv_input(cv, job_description)
    result = await run_in_threadpool(
        call_llm,
        name="score_cv",
        schema=SCORE_SCHEMA,
        system=SCORE_SYSTEM,
        user=build_user_message(inp.cv_text, inp.job_description),
        max_tokens=8000,
    )
    raw = result["score"]
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise LLMError("Claude returned a non-numeric score")
    return {
        "score": max(0, min(100, int(raw))),
        **{k: result[k] for k in SCORE_SCHEMA["required"] if k != "score"},
    }
