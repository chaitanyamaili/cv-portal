"""Gemini backend: one Interactions API call with a JSON schema, parsed JSON out.

Uses the standard library HTTP client so the image needs no extra dependency.
Errors map onto the same LLMError / LLMTimeout as the Claude backend.
"""
import json
import os
import socket
import urllib.error
import urllib.request

from cvtool.common.llm_errors import LLMError, LLMTimeout

DEFAULT_MODEL = "gemini-4-hydrogen"
ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/interactions"
TIMEOUT_SECONDS = 100  # same budget as Claude: under Kong's 120 s read_timeout


def _post(body: dict, api_key: str) -> dict:
    req = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(body).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise LLMError("Gemini rate limit reached (free-tier quota); try again later") from e
        raise LLMError(f"Gemini API error: HTTP {e.code}") from e
    except (TimeoutError, socket.timeout) as e:
        raise LLMTimeout("Gemini request timed out") from e
    except urllib.error.URLError as e:
        if isinstance(e.reason, (TimeoutError, socket.timeout)):
            raise LLMTimeout("Gemini request timed out") from e
        raise LLMError("Gemini API unreachable") from e
    except json.JSONDecodeError as e:
        raise LLMError("Gemini returned a non-JSON response") from e


def _output_text(data: dict) -> str | None:
    for step in data.get("steps") or []:
        if step.get("type") != "model_output":
            continue
        for block in step.get("content") or []:
            if block.get("type") == "text" and isinstance(block.get("text"), str):
                return block["text"]
    return None


def complete_json(*, schema: dict, system: str, user: str, max_tokens: int) -> dict:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise LLMError("GEMINI_API_KEY is not set")

    data = _post(
        {
            "model": os.environ.get("GEMINI_MODEL", DEFAULT_MODEL),
            "system_instruction": system,
            "input": user,
            "generation_config": {"max_output_tokens": max_tokens},
            "response_format": {"type": "text", "mime_type": "application/json", "schema": schema},
            "store": False,
        },
        api_key,
    )

    status = data.get("status")
    if status == "incomplete":
        raise LLMError("Gemini response was truncated")
    if status != "completed":
        raise LLMError(f"Gemini request did not complete (status: {status})")
    text = _output_text(data)
    if text is None:
        raise LLMError("Gemini returned no structured output")
    try:
        result = json.loads(text)
    except json.JSONDecodeError as e:
        raise LLMError("Gemini returned invalid JSON") from e
    return result
