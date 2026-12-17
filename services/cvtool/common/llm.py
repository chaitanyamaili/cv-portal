"""Thin Claude wrapper: one forced tool call in, its JSON input out."""
import copy
import os

import anthropic

DEFAULT_MODEL = "claude-sonnet-5-5"
TIMEOUT_SECONDS = 110  # below Kong's 120 s read_timeout

_client: anthropic.Anthropic | None = None


class LLMError(Exception):
    pass


class LLMTimeout(LLMError):
    pass


FAKE_RESPONSES: dict[str, dict] = {
    "score_cv": {
        "score": 72,
        "matched_keywords": ["python", "apis"],
        "missing_keywords": ["kubernetes"],
        "strengths": ["Clear dummy strength"],
        "gaps": ["Dummy gap"],
        "suggestions": ["Dummy suggestion"],
    },
    "rewrite_cv": {
        "name": "Jane Placeholder",
        "contact": "jane@example.invalid | 555-0100",
        "summary": "Dummy summary for a fake candidate.",
        "experience": [
            {
                "title": "Software Engineer",
                "company": "Example Corp",
                "dates": "2020 - 2024",
                "bullets": ["Dummy bullet one", "Dummy bullet two"],
            }
        ],
        "education": [{"name": "BSc Computing", "school": "Example University", "dates": "2016 - 2020"}],
        "skills": ["Python", "SQL"],
        "changes": ["Dummy change"],
    },
    "write_cover_letter": {
        "letter": "Dear Hiring Manager,\n\nThis is a dummy first paragraph.\n\nSincerely,\nJane Placeholder"
    },
}


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic(timeout=TIMEOUT_SECONDS)
    return _client


def complete_json(*, tool_name: str, schema: dict, system: str, user: str, max_tokens: int) -> dict:
    if os.environ.get("LLM_BACKEND") == "fake":
        return copy.deepcopy(FAKE_RESPONSES[tool_name])

    try:
        resp = _get_client().messages.create(
            model=os.environ.get("CLAUDE_MODEL", DEFAULT_MODEL),
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            tools=[{"name": tool_name, "description": "Return the structured result.", "input_schema": schema}],
            tool_choice={"type": "tool", "name": tool_name},
        )
    except anthropic.APITimeoutError as e:
        raise LLMTimeout("Claude request timed out") from e
    except anthropic.APIError as e:
        raise LLMError(f"Claude API error: {type(e).__name__}") from e

    if resp.stop_reason == "max_tokens":
        raise LLMError("Claude response was truncated")
    for block in resp.content:
        if block.type == "tool_use":
            return block.input
    raise LLMError("Claude returned no structured output")
