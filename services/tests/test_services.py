import base64
import io
import logging
from unittest.mock import patch

import pytest
from docx import Document
from fastapi.testclient import TestClient

from cvtool.common.llm import LLMError, LLMTimeout
from cvtool.cover.app import app as cover_app
from cvtool.rewrite.app import app as rewrite_app
from cvtool.score.app import app as score_app

APPS = {"score": score_app, "rewrite": rewrite_app, "cover": cover_app}
JD = {"job_description": "We need a Python engineer with API experience."}


@pytest.fixture(autouse=True)
def fake_llm(monkeypatch):
    monkeypatch.setenv("LLM_BACKEND", "fake")


def client(name):
    return TestClient(APPS[name])


def post(name, cv_bytes, filename="cv.pdf", headers=None, data=None):
    return client(name).post(
        "/",
        files={"cv": (filename, cv_bytes)},
        data={**JD, **(data or {})},
        headers=headers or {},
    )


@pytest.mark.parametrize("name", ["score", "rewrite", "cover"])
def test_health_names_service(name):
    r = client(name).get("/health")
    assert r.status_code == 200
    assert r.json() == {"service": name}


def test_score_shape(text_pdf_bytes):
    r = post("score", text_pdf_bytes)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {
        "score", "matched_keywords", "missing_keywords", "strengths", "gaps", "suggestions",
    }
    assert 0 <= body["score"] <= 100


def test_score_clamped(text_pdf_bytes):
    fake = {
        "score": 140, "matched_keywords": [], "missing_keywords": [],
        "strengths": [], "gaps": [], "suggestions": [],
    }
    with patch("cvtool.common.app.complete_json", return_value=fake):
        r = post("score", text_pdf_bytes)
    assert r.json()["score"] == 100


def test_rewrite_returns_docx(docx_cv_bytes):
    r = post("rewrite", docx_cv_bytes, filename="cv.docx")
    assert r.status_code == 200
    body = r.json()
    assert body["filename"] == "cv-ats.docx"
    assert isinstance(body["changes"], list)
    doc = Document(io.BytesIO(base64.b64decode(body["docx_base64"])))
    headings = [p.text for p in doc.paragraphs if p.style.name.startswith("Heading")]
    assert headings == ["Summary", "Experience", "Education", "Skills"]


def test_cover_returns_letter_and_docx(text_pdf_bytes):
    r = post("cover", text_pdf_bytes, data={"tone": "warm"})
    assert r.status_code == 200
    body = r.json()
    assert body["filename"] == "cover-letter.docx"
    assert body["letter"].startswith("Dear")
    doc = Document(io.BytesIO(base64.b64decode(body["docx_base64"])))
    assert any("Dear" in p.text for p in doc.paragraphs)


def test_bad_file_415():
    r = post("score", b"just some plain text, not a cv", filename="cv.pdf")
    assert r.status_code == 415


def test_blank_pdf_422(blank_pdf_bytes):
    assert post("score", blank_pdf_bytes).status_code == 422


def test_blank_pdf_no_llm_call(blank_pdf_bytes):
    with patch("cvtool.common.app.complete_json") as m:
        post("score", blank_pdf_bytes)
    m.assert_not_called()


def test_llm_timeout_504(text_pdf_bytes):
    with patch("cvtool.common.app.complete_json", side_effect=LLMTimeout("slow")):
        r = post("score", text_pdf_bytes)
    assert r.status_code == 504
    assert r.json() == {"detail": "The AI took too long. Try again."}
    assert "Traceback" not in r.text


def test_llm_error_502(text_pdf_bytes):
    with patch("cvtool.common.app.complete_json", side_effect=LLMError("bad")):
        r = post("score", text_pdf_bytes)
    assert r.status_code == 502
    assert r.json() == {"detail": "The AI response was unusable. Try again."}
    assert "Traceback" not in r.text


@pytest.mark.parametrize(
    "name,bad",
    [
        ("score", ["not", "a", "dict"]),
        ("score", {"score": 5}),
        ("score", {"score": "high", "matched_keywords": [], "missing_keywords": [],
                   "strengths": [], "gaps": [], "suggestions": []}),
        ("rewrite", {"name": "x", "changes": []}),
        ("rewrite", {"name": "x", "contact": "", "summary": "", "experience": [{"title": "t"}],
                     "education": [], "skills": [], "changes": []}),
        ("cover", {}),
    ],
)
def test_malformed_llm_output_is_502(name, bad, text_pdf_bytes):
    with patch("cvtool.common.app.complete_json", return_value=bad):
        r = post(name, text_pdf_bytes)
    assert r.status_code == 502
    assert "Traceback" not in r.text


def test_schemas_are_strict():
    from cvtool import prompts

    def check(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
            assert "minimum" not in node and "maximum" not in node
            for v in node.values():
                check(v)
        elif isinstance(node, list):
            for v in node:
                check(v)

    for s in (prompts.SCORE_SCHEMA, prompts.REWRITE_SCHEMA, prompts.COVER_SCHEMA):
        check(s)


def test_log_has_no_cv_text(docx_cv_bytes, caplog):
    import docx

    d = docx.Document()
    d.add_paragraph("SECRET-MARKER-123 senior engineer with ten years building backend services")
    buf = io.BytesIO()
    d.save(buf)
    with caplog.at_level(logging.DEBUG):
        r = post("score", buf.getvalue(), filename="cv.docx", headers={"X-User-Id": "u-1"})
    assert r.status_code == 200
    assert "SECRET-MARKER-123" not in caplog.text
    assert any("user=u-1" in rec.getMessage() for rec in caplog.records)


def test_access_log_emits_without_caplog(text_pdf_bytes, monkeypatch):
    """Production has no root logging config: our logger must emit INFO on its own."""
    from cvtool.common.app import create_app

    create_app("score")
    create_app("score")  # idempotent: no duplicate handler
    access = logging.getLogger("cvtool.access")
    handlers = [h for h in access.handlers if getattr(h, "_cvtool_access", False)]
    assert len(handlers) == 1
    assert access.getEffectiveLevel() <= logging.INFO

    stream = io.StringIO()
    monkeypatch.setattr(handlers[0], "stream", stream)
    post("score", text_pdf_bytes, headers={"X-User-Id": "u-9"})
    assert "service=score user=u-9 path=/ status=200" in stream.getvalue()


def test_unhandled_exception_logs_500(monkeypatch):
    from cvtool.common.app import create_app

    app = create_app("boom")

    @app.get("/explode")
    def explode():
        raise RuntimeError("x")

    handler = next(h for h in logging.getLogger("cvtool.access").handlers if getattr(h, "_cvtool_access", False))
    stream = io.StringIO()
    monkeypatch.setattr(handler, "stream", stream)
    r = TestClient(app, raise_server_exceptions=False).get("/explode")
    assert r.status_code == 500
    assert "service=boom user=- path=/explode status=500" in stream.getvalue()


def test_cover_rejects_unknown_tone_422(text_pdf_bytes):
    r = post("cover", text_pdf_bytes, data={"tone": "friendly"})
    assert r.status_code == 422
    assert "professional, warm, enthusiastic, concise" in r.json()["detail"]


def test_cover_rejects_unknown_tone_without_llm_call(text_pdf_bytes):
    with patch("cvtool.common.app.complete_json") as m:
        post("cover", text_pdf_bytes, data={"tone": "friendly"})
    m.assert_not_called()


def test_docs_endpoints_disabled():
    c = client("score")
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert c.get(path).status_code == 404


async def test_slow_llm_does_not_block_health(text_pdf_bytes, monkeypatch):
    """The sync Claude call must run off the event loop, so /health stays fast."""
    import asyncio
    import time

    import httpx

    def slow(**kwargs):
        time.sleep(1.0)
        return {"score": 50, "matched_keywords": [], "missing_keywords": [],
                "strengths": [], "gaps": [], "suggestions": []}

    monkeypatch.setattr("cvtool.common.app.complete_json", slow)
    transport = httpx.ASGITransport(app=score_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        slow_req = asyncio.create_task(
            c.post("/", files={"cv": ("cv.pdf", text_pdf_bytes)}, data=JD)
        )
        await asyncio.sleep(0.2)  # let the slow call get in flight
        start = time.monotonic()
        health = await c.get("/health")
        elapsed = time.monotonic() - start
        assert health.status_code == 200
        assert elapsed < 0.5
        assert not slow_req.done()
        assert (await slow_req).status_code == 200
