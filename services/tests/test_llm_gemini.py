import io
import json
import socket
import urllib.error

import pytest

from cvtool.common import llm, llm_gemini
from cvtool.common.llm_errors import LLMError, LLMTimeout

SCHEMA = {"type": "object", "properties": {"score": {"type": "integer"}}, "required": ["score"]}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _completed(text):
    return {
        "id": "i1",
        "status": "completed",
        "steps": [
            {"type": "user_input", "content": [{"type": "text", "text": "ignored"}]},
            {"type": "model_output", "content": [{"type": "text", "text": text}]},
        ],
    }


@pytest.fixture
def gemini_env(monkeypatch):
    monkeypatch.setenv("LLM_BACKEND", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)


def _stub(monkeypatch, *, body=None, exc=None):
    seen = {}

    def fake_urlopen(req, timeout):
        seen["req"], seen["timeout"] = req, timeout
        if exc:
            raise exc
        return FakeResponse(json.dumps(body).encode() if not isinstance(body, bytes) else body)

    monkeypatch.setattr(llm_gemini.urllib.request, "urlopen", fake_urlopen)
    return seen


def _call():
    return llm.complete_json(name="score_cv", schema=SCHEMA, system="sys", user="usr", max_tokens=321)


def test_dispatches_to_gemini_and_parses_json(monkeypatch, gemini_env):
    seen = _stub(monkeypatch, body=_completed('{"score": 81}'))
    assert _call() == {"score": 81}

    req = seen["req"]
    assert req.full_url == "https://generativelanguage.googleapis.com/v1beta/interactions"
    assert req.get_method() == "POST"
    assert req.get_header("X-goog-api-key") == "test-key"
    assert seen["timeout"] == 100
    sent = json.loads(req.data)
    assert sent == {
        "model": "gemini-4-hydrogen",
        "system_instruction": "sys",
        "input": "usr",
        "generation_config": {"max_output_tokens": 321},
        "response_format": {"type": "text", "mime_type": "application/json", "schema": SCHEMA},
        "store": False,
    }


def test_model_override(monkeypatch, gemini_env):
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    seen = _stub(monkeypatch, body=_completed('{"score": 1}'))
    _call()
    assert json.loads(seen["req"].data)["model"] == "gemini-3.5-flash-lite"


def test_key_not_in_url_or_body(monkeypatch, gemini_env):
    seen = _stub(monkeypatch, body=_completed('{"score": 1}'))
    _call()
    assert "test-key" not in seen["req"].full_url
    assert b"test-key" not in seen["req"].data


def test_missing_key(monkeypatch, gemini_env):
    monkeypatch.delenv("GEMINI_API_KEY")
    with pytest.raises(LLMError, match="GEMINI_API_KEY"):
        _call()


@pytest.mark.parametrize(
    "body, message",
    [
        ({"status": "incomplete", "steps": []}, "truncated"),
        ({"status": "failed", "steps": [], "errors": [{"code": "x", "message": "boom"}]}, "did not complete"),
        ({"status": "completed", "steps": []}, "no structured output"),
        (_completed("not json"), "invalid JSON"),
    ],
)
def test_bad_responses_raise_llm_error(monkeypatch, gemini_env, body, message):
    _stub(monkeypatch, body=body)
    with pytest.raises(LLMError, match=message) as exc:
        _call()
    assert not isinstance(exc.value, LLMTimeout)


def test_non_json_http_body(monkeypatch, gemini_env):
    _stub(monkeypatch, body=b"<html>oops</html>")
    with pytest.raises(LLMError, match="non-JSON"):
        _call()


def _http_error(code):
    return urllib.error.HTTPError(llm_gemini.ENDPOINT, code, "err", {}, io.BytesIO(b"{}"))


def test_rate_limit(monkeypatch, gemini_env):
    _stub(monkeypatch, exc=_http_error(429))
    with pytest.raises(LLMError, match="rate limit"):
        _call()


def test_http_error(monkeypatch, gemini_env):
    _stub(monkeypatch, exc=_http_error(400))
    with pytest.raises(LLMError, match="HTTP 400"):
        _call()


@pytest.mark.parametrize(
    "exc", [TimeoutError("t"), socket.timeout("t"), urllib.error.URLError(TimeoutError("t"))]
)
def test_timeouts_raise_llm_timeout(monkeypatch, gemini_env, exc):
    _stub(monkeypatch, exc=exc)
    with pytest.raises(LLMTimeout):
        _call()


def test_unreachable(monkeypatch, gemini_env):
    _stub(monkeypatch, exc=urllib.error.URLError("dns failure"))
    with pytest.raises(LLMError, match="unreachable") as exc:
        _call()
    assert not isinstance(exc.value, LLMTimeout)


def test_service_returns_502_on_gemini_error(monkeypatch, gemini_env, docx_cv_bytes, caplog):
    # Error mapping is shared with Claude: an LLMError from Gemini is a 502 with detail.
    from fastapi.testclient import TestClient

    from cvtool.score.app import app

    _stub(monkeypatch, exc=_http_error(429))
    r = TestClient(app).post(
        "/", files={"cv": ("cv.docx", docx_cv_bytes)}, data={"job_description": "Python role"}
    )
    assert r.status_code == 502
    assert r.json() == {"detail": "The AI response was unusable. Try again."}
    # The reason is logged for the owner; CV text is not.
    assert "llm_error=Gemini rate limit reached" in caplog.text
    assert "Jane" not in caplog.text and "Python engineer" not in caplog.text
