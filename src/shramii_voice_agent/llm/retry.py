"""Bounded retries for transient Gemini and structured-output failures."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TypeVar

from google.genai.errors import APIError
from langchain_core.exceptions import OutputParserException
from pydantic import ValidationError

T = TypeVar("T")


def _retryable(exc: Exception) -> bool:
    if isinstance(exc, (TimeoutError, OutputParserException, ValidationError)):
        return True
    return isinstance(exc, APIError) and exc.code in {429, 500, 502, 503, 504}


def call_with_retry(operation: Callable[[], T]) -> T:
    """Retry temporary failures up to three times; propagate permanent failures."""
    for attempt in range(3):
        try:
            return operation()
        except Exception as exc:
            if attempt == 2 or not _retryable(exc):
                raise
            time.sleep(2 ** attempt)
    raise AssertionError("unreachable")
