from types import SimpleNamespace

import anthropic
import httpx
import pytest

from cvtool.common import llm

SCHEMA = {"type": "object"}


class StubMessages:
    def __init__(self, result=None, exc=None):
        self.result, self.exc, self.kwargs = result, exc, None

    def create(self, **kwargs):
        self.kwargs = kwargs
        if self.exc:
            raise self.exc
        return self.result


def _stub(monkeypatch, result=None, exc=None):
    messages = StubMessages(result, exc)
    monkeypatch.setattr(llm, "_client", SimpleNamespace(beta=SimpleNamespace(messages=messages)))
    return messages


def _call():
    return llm.complete_json(name="score_cv", schema=SCHEMA, system="s", user="u", max_tokens=123)


def _text(stop_reason, text):
    return SimpleNamespace(stop_reason=stop_reason, content=[SimpleNamespace(type="text", text=text)])


def test_returns_parsed_json(monkeypatch):
    m = _stub(monkeypatch, _text("end_turn", '{"score": 70}'))
    assert _call() == {"score": 70}
    assert m.kwargs["max_tokens"] == 123
    assert m.kwargs["output_config"]["format"]["schema"] is SCHEMA
    assert m.kwargs["output_config"]["format"]["type"] == "json_schema"


def test_max_tokens_stop_raises(monkeypatch):
    _stub(monkeypatch, _text("max_tokens", '{"score": 1}'))
    with pytest.raises(llm.LLMError):
        _call()


def test_refusal_raises(monkeypatch):
    _stub(monkeypatch, _text("refusal", ""))
    with pytest.raises(llm.LLMError):
        _call()


def test_invalid_json_raises(monkeypatch):
    _stub(monkeypatch, _text("end_turn", "not json"))
    with pytest.raises(llm.LLMError):
        _call()


def test_no_text_block_raises(monkeypatch):
    _stub(monkeypatch, SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="thinking")]))
    with pytest.raises(llm.LLMError):
        _call()


def test_timeout_raises_llmtimeout(monkeypatch):
    exc = anthropic.APITimeoutError(request=httpx.Request("POST", "https://x"))
    _stub(monkeypatch, exc=exc)
    with pytest.raises(llm.LLMTimeout):
        _call()


def test_fake_backend_no_network(monkeypatch):
    monkeypatch.setenv("LLM_BACKEND", "fake")
    _stub(monkeypatch, exc=AssertionError("network called"))
    assert "score" in _call()
