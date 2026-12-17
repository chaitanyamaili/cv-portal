from types import SimpleNamespace

import anthropic
import httpx
import pytest

from cvtool.common import llm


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
    monkeypatch.setattr(llm, "_client", SimpleNamespace(messages=messages))
    return messages


def _call():
    return llm.complete_json(
        tool_name="score_cv", schema={"type": "object"}, system="s", user="u", max_tokens=123
    )


def _msg(stop_reason, blocks):
    return SimpleNamespace(stop_reason=stop_reason, content=blocks)


def test_returns_tool_input(monkeypatch):
    block = SimpleNamespace(type="tool_use", name="score_cv", input={"score": 70})
    m = _stub(monkeypatch, _msg("tool_use", [block]))
    assert _call() == {"score": 70}
    assert m.kwargs["max_tokens"] == 123
    assert m.kwargs["tool_choice"] == {"type": "tool", "name": "score_cv"}


def test_max_tokens_stop_raises(monkeypatch):
    block = SimpleNamespace(type="tool_use", name="score_cv", input={"score": 1})
    _stub(monkeypatch, _msg("max_tokens", [block]))
    with pytest.raises(llm.LLMError):
        _call()


def test_no_tool_block_raises(monkeypatch):
    _stub(monkeypatch, _msg("end_turn", [SimpleNamespace(type="text", text="hi")]))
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
