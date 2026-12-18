"""Errors shared by every LLM backend; the services map them to 502 / 504."""


class LLMError(Exception):
    pass


class LLMTimeout(LLMError):
    pass
