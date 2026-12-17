"""Shared FastAPI app factory: health, error mapping, and content-free request logging."""
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.formparsers import MultiPartParser

from cvtool.common.llm import LLMError, LLMTimeout, complete_json

log = logging.getLogger("cvtool.access")


def create_app(name: str) -> FastAPI:
    MultiPartParser.spool_max_size = 6 * 1024 * 1024
    app = FastAPI(title=f"cvtool-{name}")

    @app.get("/health")
    def health():
        return {"service": name}

    @app.exception_handler(LLMTimeout)
    async def _timeout(request: Request, exc: LLMTimeout):
        return JSONResponse({"detail": "The AI took too long. Try again."}, status_code=504)

    @app.exception_handler(LLMError)
    async def _llm_error(request: Request, exc: LLMError):
        return JSONResponse({"detail": "The AI response was unusable. Try again."}, status_code=502)

    @app.middleware("http")
    async def _access_log(request: Request, call_next):
        response = await call_next(request)
        log.info(
            "service=%s user=%s path=%s status=%s",
            name,
            request.headers.get("x-user-id", "-"),
            request.url.path,
            response.status_code,
        )
        return response

    return app


def call_llm(*, name: str, schema: dict, system: str, user: str, max_tokens: int) -> dict:
    """complete_json plus validation that the result is an object with every required key."""
    result = complete_json(name=name, schema=schema, system=system, user=user, max_tokens=max_tokens)
    if not isinstance(result, dict) or any(k not in result for k in schema["required"]):
        raise LLMError("Claude result did not match the schema")
    return result
